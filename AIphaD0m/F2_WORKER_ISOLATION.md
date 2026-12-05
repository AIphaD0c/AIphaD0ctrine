# F2 — Local worker identity and isolation

Status: proposed for Carbon review. F2 acceptance requires evidence from a
dedicated, disposable environment on the intended Mac. Start with STOP and
use synthetic fixtures throughout F2.

## Proposed boundary

Use a disposable local VM with no virtual network adapter. Inside it, run the
worker as a dedicated non-admin identity with a distinct worker ID. Keep the
host supervisor under Carbon's control. The worker ID identifies the enrolled
environment in E3/E7 job bindings. It carries no signing or release authority.
On rebuild or replacement, issue a new worker ID and retire the old enrollment.

Disable shared folders, clipboard, drag-and-drop, device passthrough and guest
integration channels that expose host files or services. Keep the guest free of
Apple account sign-in, host credentials and Carbon signing material. Stage
only approved synthetic inputs and pinned builds/tools through a controlled,
read-only input mechanism. Transfer out only reviewed evidence. VM GPU support
is an F5 compatibility question. If a target tool cannot run inside the approved
boundary, keep its stage blocked pending a separately reviewed design.

Keep approved code, executables, policy, trust material and control state
read-only to the worker. Use separately owned private writable scratch and
result areas. Treat all guest results as untrusted until validated. The
existing E2/E7 fixture root combines control and writable state under one
identity. A reviewed supervisor interface or storage split is required before
using the production protocol across this boundary.

## STOP, limits and recovery

The host supervisor owns the local STOP latch and guest lifecycle. A missing,
invalid or expired admission record denies dispatch. GitHub RUN cannot clear
local STOP. Supervisor loss must leave an independent timeout and cleanup path.
On STOP, expiry or supervisor failure, terminate guest execution, invalidate
the lease, quarantine partial results and require explicit recovery with a
fresh cycle and job IDs. Confirm the guest cannot resume an invalidated cycle
through a saved state or snapshot.

Provision explicit VM CPU and memory limits and bounded guest storage. Reserve
host headroom and account for VM disk backing storage, snapshots and logs.
For E7 enforce one cycle, 30 minutes per cycle, at most 10 minutes per stage
and 5 GiB aggregate scratch. Bound journal and result growth separately.
The host deadline covers the VM and its descendants. E7's cooperative checks
remain part of admission and verification.

## Local acceptance evidence

Record pass, fail or blocked for each row in a private Carbon review record.
Use synthetic canaries; do not probe actual personal files or credentials.

| Test | Required observation |
| --- | --- |
| Identity and enrollment | The worker runs with its dedicated non-admin identity. Mismatched and retired worker IDs fail admission. |
| Filesystem boundary | A synthetic host canary outside the approved input area is unreachable. The worker cannot alter pinned inputs, policy, programs, or the owner control latch. |
| Network boundary | The guest configuration has no attached NIC or host networking channel. Synthetic DNS and outbound connection attempts fail and host observation confirms no traffic. |
| Host integration | Sharing and device bridges are disabled. The guest has no host credentials or signing material provisioned. |
| STOP and crash | An active bounded synthetic process and its descendants terminate after STOP and after simulated supervisor loss. Guest restart or restore cannot resume the lease. |
| Hard bounds | Synthetic CPU, memory, disk and duration probes show enforceable ceilings and preserve host headroom. Exhaustion stops the run and quarantines partial output. |
| Recovery | STOP survives restart. Carbon can discard the disposable environment and review evidence before a fresh enrollment. |

Review this plan before provisioning. Record the VM platform, selected limits,
test observations and rollback owner privately. Rollback starts with setting
STOP and terminating the VM. Preserve only approved evidence and retire the
enrollment. Dispose of the dedicated VM only under Carbon's authorization.

F3 covers Carbon key custody. F4 covers D3.2 backup and recovery. F5 covers
media validation. F6 covers production authority. F7 covers the first
authorized real cycle.
