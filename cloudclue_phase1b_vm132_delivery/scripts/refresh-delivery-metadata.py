"""Refresh machine-readable status from verified Phase1B-VM132 evidence."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def update(name, edit):
    path = ROOT / name
    data = json.loads(path.read_text(encoding="utf-8"))
    edit(data)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def environment(data):
    data["project_preparation"]["k3s_installed"] = True
    data["build_and_model_readiness"]["model_cache_seeded_to_pvc"] = True
    data["latest_observed_host_check"] = {
        "observed_at_utc": "2026-12-09T03:33:25Z",
        "memory_available_gib_rounded": 6.1,
        "swap_used_mib_rounded": 552,
        "root_disk_free_gib_rounded": 87,
        "correct_backend_active": True,
        "correct_backend_http_status": 200,
        "correct_backend_rss_kib": 7860244,
        "k3s_server_rss_kib": 666060,
        "mysqld_rss_kib": 493940,
        "containerd_rss_kib": 197132,
        "k3s_active": True,
        "cloudclue_api_http_status": 200,
        "cloudclue_frontend_http_status": 200,
        "process_rss_observed_at_utc": "2026-12-09T02:39:22Z",
    }
    data["after_deployment"] = {
        "cloudclue_namespace": "deployed",
        "mysql_schema_version": 2,
        "mysql_pvc": "Bound",
        "asr_model_pvc": "Bound",
        "api_frontend_stft_asr_single_replicas": "Ready",
        "asr_image": "cloudclue-asr-worker:vm132-p1b-fix1",
        "frontend_image": "cloudclue-frontend:vm132-p1b-fix1",
        "three_role_api_game": "passed",
        "browser_single_role_stft_asr_reports": "passed",
        "whisper_resource_arms_successes": "60/60",
        "worker_scaling_successes": "120/120",
        "queued_asr_worker_restart_recovery": "passed",
        "mysql_pod_restart_pvc_persistence": "passed",
    }


def capacity(data):
    data["measured_worker_scaling"] = {
        "same_total_cpu_limit_millicores": 1000,
        "repeats_per_configuration": 3,
        "tasks_per_repeat": 20,
        "single_worker_memory_limit_mib": 512,
        "dual_worker_memory_limit_total_mib": 1024,
        "single_worker_mean_throughput_tasks_per_second": 0.48535295789793476,
        "dual_worker_mean_throughput_tasks_per_second": 0.4750259689499851,
        "single_worker_mean_completion_seconds": 41.21330204171439,
        "dual_worker_mean_completion_seconds": 42.14374824985862,
        "all_completed": "120/120",
        "input": "20 separate rooms per repeat, same 17.2868125s in-game audio per task",
        "original_worker_configuration_restored": "1 replica, 500m CPU, 512MiB memory",
    }
    data["not_measured"] = ["Pod Ready latency for A/B/C jobs", "A/B/C async task total latency",
        "PaddleOCR memory", "ASR Deployment Pod memory peak", "three simultaneous browser users",
        "in-flight task lease reclaim after forced interruption"]
    data["measured_restart_recovery"] = {"room": "F11CA5DB", "asr_task_id": 127,
        "worker_pending_recovery": "passed", "mysql_pvc_persistence": "passed",
        "worker_duration_seconds": 3.98463, "initial_memavailable_kib": 6250348,
        "final_memavailable_kib": 6471328, "original_service_http_after": 200,
        "evidence": "logs/restart-recovery.json"}
    data["gate"] = "K3s and CloudClue single replicas ready; three-role API game, browser reports, Whisper arms, worker scaling, queued worker recovery and MySQL persistence passed; in-flight lease reclaim remains unverified"


def manifest(data):
    data["k3s"]["node_ready"] = True
    data["application_images"]["image_builds_completed"] = True
    data["application_images"]["deployed_image_tags"] = {
        "backend": "cloudclue-backend:vm132-p1b",
        "frontend": "cloudclue-frontend:vm132-p1b-fix1",
        "asr_worker": "cloudclue-asr-worker:vm132-p1b-fix1",
    }
    data["whisper_model_cache"]["seeded_to_pvc"] = True
    data["deployment_scripts"] = ["scripts/install.sh", "scripts/build-images.sh", "scripts/deploy.sh",
        "scripts/repair-asr.sh", "scripts/repair-frontend.sh", "scripts/benchmark-whisper.sh",
        "scripts/benchmark-worker-scaling.sh", "scripts/verify-restart-recovery.py",
        "scripts/backup.sh", "scripts/uninstall.sh"]
    data["system_changes_currently_applied"] = [
        "project directory with source, tools, model cache and experiment results",
        "K3s v1.37.3+k3s1 systemd service and bundled containerd",
        "CloudClue namespace with ResourceQuota, MySQL StatefulSet, API/frontend/STFT/ASR deployments",
        "CloudClue ClusterIP services, MySQL 5Gi PVC and ASR model cache 2Gi PVC",
        "app images imported to K3s containerd k8s.io namespace",
    ]
    data["system_changes_not_applied"] = ["Docker", "system Python/Conda changes", "PaddleOCR",
        "BALP/TARA models", "intelligent autoscaling controller", "public Kubernetes or game endpoint"]


update("server_environment.json", environment)
update("capacity_profile.json", capacity)
update("installation_manifest.json", manifest)
