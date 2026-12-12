# Resource recommendations (provisional)

- Existing Phase 1A Windows sampling showed roughly 284–295 MiB peak RSS under local benchmark, and ~131 MiB post-load RSS. These are Windows host figures, not Linux cgroup limits.
- First Linux experiment should start at one ASR Pod with 500m CPU quota, one Whisper thread and 512Mi memory limit (Arm A). Deployment YAML uses 250m/384Mi requests and 500m/512Mi limits only to make this trial reproducible.
- Do not start a second ASR Pod by default on 2 vCPU / 4GiB. Leave room for kubelet/system, API, MySQL, STFT and monitoring; their actual allocations are unknown.
- Do not increase quota or adjust other coursework resources to make the test pass. Stop after OOM or severe throttling, capture cgroup/events/logs, and review before testing a higher-memory arm.
- The low overlay quota is a namespace budget template, not proof the node has matching allocatable capacity. Reconcile it only after reading the existing cluster state and ensuring namespace isolation.
- No final requests/limits recommendation is supported until Linux RSS, throttling, RTF and application coexistence are measured.
