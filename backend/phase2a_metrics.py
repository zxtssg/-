"""Database-backed, bounded-label game gauges for the single API scrape target."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select


STAGES = ("created", "joined", "evidence", "analysis", "conclusion", "revealed")
ROLES = ("listener", "staff", "reporter", "unassigned")
TASK_TYPES = ("stft", "asr")
STATUSES = ("pending", "running", "succeeded", "failed")


def game_metric_lines(db, Room, Member, Shared, Submission, AnalysisTask):
    current = datetime.now(timezone.utc)
    cutoff = (current - timedelta(minutes=15)).isoformat()
    short_cutoff = (current - timedelta(seconds=60)).isoformat()
    members = db.execute(select(Member.room_id, Member.role, Member.last_active_at)).all()
    active = [(room_id, role) for room_id, role, seen in members if seen and seen >= cutoff]
    active_rooms = {room_id for room_id, _ in active}
    recent = [(room_id, role) for room_id, role, seen in members if seen and seen >= short_cutoff]
    recent_rooms = {room_id for room_id, _ in recent}
    roles = Counter(role or "unassigned" for _, role in active)
    rooms = db.execute(select(Room.id, Room.status)).all()
    shared = db.execute(select(Shared.room_id, Shared.clue_id)).all()
    tasks = db.execute(select(AnalysisTask.room_id, AnalysisTask.task_type,
                              AnalysisTask.status, AnalysisTask.public)).all()
    submissions = {row[0] for row in db.execute(select(Submission.room_id)).all()}
    clues_by_room = defaultdict(set)
    for room_id, clue_id in shared:
        clues_by_room[room_id].add(clue_id)
    tasks_by_room = defaultdict(int)
    task_counts = Counter()
    public_reports = 0
    for room_id, kind, status, public in tasks:
        tasks_by_room[room_id] += 1
        task_counts[kind or "stft", status] += 1
        public_reports += int(bool(public))
    room_stages = Counter()
    for room_id, status in rooms:
        if room_id not in active_rooms:
            continue
        if status == "revealed": stage = "revealed"
        elif room_id in submissions: stage = "conclusion"
        elif tasks_by_room[room_id]: stage = "analysis"
        elif clues_by_room[room_id]: stage = "evidence"
        elif any(rid == room_id and role for rid, role in active): stage = "joined"
        else: stage = "created"
        room_stages[stage] += 1
    lines = ["# Active means a room join or authenticated room request in the preceding 15 minutes.",
             "# TYPE game_active_rooms gauge", f"game_active_rooms {len(active_rooms)}",
             "# TYPE game_active_players gauge", f"game_active_players {len(active)}",
             "# TYPE game_active_rooms_60s gauge", f"game_active_rooms_60s {len(recent_rooms)}",
             "# TYPE game_active_players_60s gauge", f"game_active_players_60s {len(recent)}",
             "# TYPE game_rooms_without_analysis_60s gauge",
             f"game_rooms_without_analysis_60s {sum(tasks_by_room[room_id] == 0 for room_id in recent_rooms)}",
             "# TYPE game_active_players_by_role gauge"]
    lines += [f'game_active_players_by_role{{role="{role}"}} {roles[role]}' for role in ROLES]
    lines += ["# TYPE game_rooms_by_stage gauge"]
    lines += [f'game_rooms_by_stage{{stage="{stage}"}} {room_stages[stage]}' for stage in STAGES]
    lines += ["# TYPE game_shared_clues gauge", f"game_shared_clues {sum(not clue.startswith(('F','A')) for _, clue in shared)}",
              "# TYPE game_public_reports gauge", f"game_public_reports {public_reports}",
              "# TYPE analysis_tasks_by_type_status gauge"]
    lines += [f'analysis_tasks_by_type_status{{task_type="{kind}",status="{status}"}} {task_counts[kind,status]}'
              for kind in TASK_TYPES for status in STATUSES]
    lines += ["# TYPE analysis_completed_tasks_total counter"]
    lines += [f'analysis_completed_tasks_total{{task_type="{kind}"}} {task_counts[kind,"succeeded"]}' for kind in TASK_TYPES]
    lines += ["# TYPE analysis_failed_tasks_total counter"]
    lines += [f'analysis_failed_tasks_total{{task_type="{kind}"}} {task_counts[kind,"failed"]}' for kind in TASK_TYPES]
    return lines
