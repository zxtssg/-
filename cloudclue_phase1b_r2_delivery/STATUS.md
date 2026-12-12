# STATUS — CloudClue Phase 1B-R2

**ECS connected; capacity/deployment gate failed.** SSH and the initial Kubernetes read-only audit worked. The node became unresponsive during later inspection: high load average, many control-plane/monitoring restarts, kubelet probe and API Lease timeouts, and Kubernetes API refused/timed out. No CloudClue resources were applied and no existing workload was changed.

- Real Linux Whisper inference: not run due risk to the unstable shared single-node cluster.
- Arm A/B, concurrency, dual worker, coexistence, Pod startup, MySQL migration: not run.
- Existing Prometheus, Metrics Server, Adapter, VPA observed; custom APIService not modified.
- No OOM kill found in the last-24-hour kernel log scan; restart root cause not confirmed.
- ECS available memory about 1.1 GiB, no swap; instantaneous node CPU 49%, memory 68%; load average peaked at 28.42 on 2 vCPU.
- No StorageClass/PVC/PV returned; no evidence available for the model cache claim.
- Do not proceed to Phase 2 until the cluster owner stabilizes the control plane and Pod metrics are readable.
