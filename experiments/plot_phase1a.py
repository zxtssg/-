"""Generate lightweight reproducible SVG charts using only Python stdlib."""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DELIVERY = ROOT / "cloudclue_phase1a_delivery"
FIG = DELIVERY / "figures"
COLORS = {"1": "#2563eb", "2": "#e87522", "stft": "#4b5563",
    "STFT": "#4b5563", "STFT p95": "#9ca3af",
    "Whisper 1 thread": "#2563eb", "Whisper 1 thread p95": "#93c5fd",
    "Whisper 2 threads": "#e87522", "Whisper 2 threads p95": "#fdba74"}


def read(name: str) -> list[dict[str, str]]:
    with (DELIVERY / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def svg(title: str, xlabel: str, ylabel: str, data: list[tuple[float, float, str, str]], xlabels=None, y_max=None):
    w, h = 960, 540
    left, right, top, bottom = 90, 35, 70, 90
    pw, ph = w - left - right, h - top - bottom
    xs = [x for x, _, _, _ in data]
    ys = [y for _, y, _, _ in data if math.isfinite(y)]
    xmin, xmax = min(xs), max(xs)
    ymax = y_max or (max(ys) * 1.15 if ys else 1)
    ymax = max(ymax, 0.001)
    xmap = lambda x: left + (x - xmin) / max(1e-9, xmax - xmin) * pw
    ymap = lambda y: top + ph - y / ymax * ph
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#fff"/>',
        f'<text x="{w/2}" y="34" text-anchor="middle" font-family="Segoe UI,Arial" font-size="22" font-weight="600">{title}</text>']
    for i in range(6):
        y = top + ph * i / 5
        val = ymax * (5-i) / 5
        out.append(f'<line x1="{left}" y1="{y}" x2="{w-right}" y2="{y}" stroke="#e5e7eb"/>')
        out.append(f'<text x="{left-12}" y="{y+5}" text-anchor="end" font-family="Segoe UI,Arial" font-size="12" fill="#374151">{val:.2f}</text>')
    out += [f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top+ph}" stroke="#374151"/>',
        f'<line x1="{left}" y1="{top+ph}" x2="{w-right}" y2="{top+ph}" stroke="#374151"/>',
        f'<text x="{w/2}" y="{h-28}" text-anchor="middle" font-family="Segoe UI,Arial" font-size="15">{xlabel}</text>',
        f'<text transform="translate(24 {h/2}) rotate(-90)" text-anchor="middle" font-family="Segoe UI,Arial" font-size="15">{ylabel}</text>']
    if xlabels:
        for x, label in xlabels:
            out.append(f'<text x="{xmap(x)}" y="{top+ph+24}" text-anchor="middle" font-family="Segoe UI,Arial" font-size="12">{label}</text>')
    for x, y, series, label in data:
        if not math.isfinite(y):
            continue
        color = COLORS.get(series, "#2563eb")
        out.append(f'<circle cx="{xmap(x)}" cy="{ymap(y)}" r="5" fill="{color}"/>')
    legend = {}
    for _, _, series, label in data:
        legend[series] = label
    for i, (series, label) in enumerate(legend.items()):
        x = left + i * 170
        color = COLORS.get(series, "#2563eb")
        out += [f'<circle cx="{x}" cy="{h-58}" r="5" fill="{color}"/>',
            f'<text x="{x+12}" y="{h-54}" font-family="Segoe UI,Arial" font-size="12">{label}</text>']
    out.append('</svg>')
    return '\n'.join(out)


def write(name, title, xlabel, ylabel, data, xlabels=None, ymax=None):
    (FIG / name).write_text(svg(title, xlabel, ylabel, data, xlabels, ymax), encoding="utf-8")


def main():
    FIG.mkdir(parents=True, exist_ok=True)
    stft = read("stft_benchmark.csv")
    asr = read("whisper_benchmark.csv")
    startup = read("model_startup_benchmark.csv")
    pilot = read("worker_concurrency_results.csv")
    metrics = []
    for name, rows in (("STFT", stft), ("Whisper 1 thread", [r for r in asr if r["cpu_threads"] == "1"]),
                       ("Whisper 2 threads", [r for r in asr if r["cpu_threads"] == "2"])):
        vals = sorted(float(r["worker_compute_seconds"] if name == "STFT" else r["execution_time_seconds"]) for r in rows)
        metrics.append((name, sum(vals)/len(vals), vals[math.ceil(.95*len(vals))-1]))
    data=[]
    for i,(label,avg,p95) in enumerate(metrics):
        data += [(i-.12,avg,label,label),(i+.12,p95,label+" p95",label+" P95")]
    write("stft_whisper_compare.svg","每任务实际执行时间：STFT 与 Whisper","任务类型/线程配置","秒",data,
        [(0,"STFT"),(1,"Whisper 1T"),(2,"Whisper 2T")],max(y for _,y,_,_ in data)*1.15)

    scat=[]
    for r in asr:
        scat.append((float(r["audio_duration_seconds"]),float(r["execution_time_seconds"]),r["cpu_threads"],f"CPU {r['cpu_threads']} thread"))
    write("audio_duration_vs_inference.svg","音频时长与 Whisper 推理时间","音频时长（秒）","推理时间（秒）",scat)

    by_bucket=[]
    for thread in ("1","2"):
        for bucket in (5,10,20,30,60):
            rs=[r for r in asr if r["cpu_threads"]==thread and re.search(rf"speech-{bucket:02d}s-",r["audio_id"])]
            by_bucket.append((bucket,sum(float(r["execution_time_seconds"]) for r in rs)/len(rs),thread,f"CPU {thread} thread"))
    write("cpu_thread_comparison.svg","不同输入长度下的 CPU 线程对比","名义时长档（秒）","平均推理时间（秒）",by_bucket,[(x,str(x)) for x in (5,10,20,30,60)])

    startup_data=[]
    for i,thread in enumerate(("1","2")):
        rs=[r for r in startup if r["cpu_threads"]==thread]
        startup_data.append((i-.08,sum(float(r["fresh_process_start_to_ready_seconds"]) for r in rs)/len(rs),thread,f"{thread} thread: fresh process to ready"))
        ar=[r for r in asr if r["cpu_threads"]==thread]
        startup_data.append((i+.08,sum(float(r["execution_time_seconds"]) for r in ar)/len(ar),thread+" warm",f"{thread} thread: warm inference average"))
    write("startup_vs_hot_inference.svg","新进程模型就绪时间与热推理耗时","线程配置","秒",startup_data,[(0,"1 thread"),(1,"2 threads")])

    memory=[]
    for i,thread in enumerate(("1","2")):
        rs=[r for r in startup if r["cpu_threads"]==thread]
        memory += [(i-.08,sum(float(r["rss_after_load_bytes"]) for r in rs)/len(rs)/1048576,"loaded","Model resident RSS"),
            (i+.08,max(float(r["peak_rss_bytes_sampled_10ms"]) for r in asr if r["cpu_threads"]==thread)/1048576,"peak","Peak RSS sampled every 10 ms")]
    COLORS["loaded"]="#2563eb"; COLORS["peak"]="#e87522"
    write("whisper_memory.svg","Whisper Worker 模型常驻与推理 RSS","线程配置","MiB",memory,[(0,"1 thread"),(1,"2 threads")])

    p_data=[]
    for worker in (1,2):
        for count in (1,5,10,20):
            r=next(x for x in pilot if x["worker_count"]==str(worker) and x["submitted"]==str(count))
            p_data.append((count,float(r["throughput_tasks_per_second"]),str(worker),f"{worker} worker(s), total thread budget 2"))
    write("worker_throughput.svg","单/双 Worker Pilot 吞吐量","任务数/输入集合大小","成功任务/秒",p_data,[(x,str(x)) for x in (1,5,10,20)])

    rtf=[]
    for thread in ("1","2"):
        for bucket in (5,10,20,30,60):
            rs=[r for r in asr if r["cpu_threads"]==thread and re.search(rf"speech-{bucket:02d}s-",r["audio_id"])]
            rtf.append((bucket,sum(float(r["rtf"]) for r in rs)/len(rs),thread,f"CPU {thread} thread"))
    write("rtf_by_duration.svg","输入长度档与 Real-Time Factor","名义时长档（秒）","RTF（推理秒/音频秒）",rtf,[(x,str(x)) for x in (5,10,20,30,60)])

    acc=[]
    for i,thread in enumerate(("1","2")):
        rs=[r for r in asr if r["cpu_threads"]==thread]
        acc += [(i-.08,sum(float(r["wer"]) for r in rs)/len(rs)*100,"wer","WER"),
            (i+.08,sum(float(r["cer"]) for r in rs)/len(rs)*100,"cer","CER")]
    COLORS["wer"]="#2563eb"; COLORS["cer"]="#e87522"
    write("recognition_error_rates.svg","合成英语语料识别错误率","线程配置","错误率（%）",acc,[(0,"1 thread"),(1,"2 threads")])

    print(f"generated {len(list(FIG.glob('*.svg')))} SVG charts in {FIG}")


if __name__ == "__main__":
    main()
