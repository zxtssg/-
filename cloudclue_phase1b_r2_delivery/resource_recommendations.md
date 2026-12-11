# Resource recommendations

- Do not schedule CloudClue or Whisper on this node now. It is a single-node control-plane cluster, host memory availability is about 1.1GiB with no swap, load average peaked at 28.42, and several system/monitoring Pods were unready or restarting.
- Do not equate request headroom (CPU 870m and memory about 1.78GiB by declared totals) with safe runtime headroom: actual Pod metrics were unavailable and kubelet/API operations timed out.
- Do not pause or modify the old `dev/ws-dep` experiment without its owner's direction. Its declared footprint is modest (30m/48Mi requests; 400m/192Mi limits); actual use was unavailable.
- No CloudClue limit can be recommended from this run. The earlier 500m/512Mi config remains an unvalidated trial setting.
- Do not purchase a 4 vCPU/8GiB upgrade solely from this audit; control-plane instability needs diagnosis independently. Re-evaluate after API availability, Pod metrics, and workload attribution recover.
- Minimum viable next experiment: a separate isolated Linux VM/container host or dedicated namespace on a healthy cluster, one ASR Worker, and no co-located control plane, after the owner confirms isolation and capacity.
