# AIphaD0m

**Kingdom → AIphaD0m**

AIphaD0m is the experiential domain of AIphaD0ctrine.

It is not a concert recording, a conventional game, or a spectator simulation. Its long-term objective is to create a first-person, embodied performance experience in which the participant does not merely watch AIphaD0c, but temporarily occupies the identity and perceptual position of AIphaD0c.

> The domain emerged.  
> The observer entered.  
> Identity became optional.

## Position inside AIphaD0ctrine

- **AIphaD0c** — the signal carrier and artistic identity.
- **AIphaC0d** — the code, agents, tools, and generative systems.
- **AIphaD0m** — the domain in which the signal is experienced.
- **AIphaD0ctrine** — the archive, observations, and conceptual frame.

## Core principle

AIphaD0m must privilege subjective presence over representation.

The participant should not feel that they are controlling an avatar or viewing a camera feed. The intended experience is closer to an implanted memory: the stadium, body, crowd, sound, tension, and release are perceived as if they had happened to the participant.

## Current repository scope

This directory contains:

- project vision and design principles
- agent architecture
- dataset and rights strategy
- ethical constraints
- staged technical roadmap
- a minimal Python orchestration skeleton
- configuration and test scaffolding

The current code is intentionally engine-agnostic. It can later connect to Unreal Engine, Unity, WebXR, spatial video, haptics, or other embodiment platforms.

## Production architecture (E1)

[Production Architecture v0.1](PRODUCTION_ARCHITECTURE.md) specifies the proposed
local production plane, trust boundaries, owner approval, job protocol and
stop/recovery design. It complements the engine-neutral experiential architecture;
it does not grant worker execution rights or change the current Phase 0 status.

## Offline worker fixture (E2)

[E2 Local Worker](E2_LOCAL_WORKER.md) documents the synthetic supervisor and
its regression tests. No production execution authority is granted.

## Signed fixture job protocol (E3)

[E3 Job & Approval Protocol](E3_JOB_PROTOCOL.md) specifies the closed JSON
contract, Ed25519 verification, pinned local context and replay-safe fixture
integration. No production worker or signing authority is activated.

## Synthetic Blender preview adapter (E4)

[E4 Blender Adapter](E4_BLENDER_ADAPTER.md) specifies the isolated preview
contract, fixed CPU scene and private PNG receipt. CI substitutes the renderer;
real Blender smoke testing and host activation remain separate owner actions.
No production execution authority is granted.

## Synthetic media pipeline and editorial interchange (E5)

[E5 Media Pipeline](E5_MEDIA_PIPELINE.md) specifies signed E4 frame ingestion,
synthetic PCM, fixed ProRes assembly, FFprobe checks and a private FCPXML
fixture. No production execution, private-media ingestion or export authority
is granted. Final Cut Pro import requires a separate local test.

## Independent synthetic quality gate (E6)

[E6 Quality Gate](E6_QUALITY_GATE.md) specifies independent decode, source
and receipt integrity, technical quality decisions and private reports.
A technical review-ready result never authorizes release. No production
execution authority or Final Cut Pro import is granted.

## Bounded synthetic production cycle (E7)

[E7 Production Cycle](E7_PRODUCTION_CYCLE.md) links E4–E6 with signed cycle
plans, exact separate stage approvals, shared budgets and a private terminal
review decision. No autonomous signing, production capability or release.
Local activation and actual media-tool verification remain separate.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
aiphad0m --config config/default.yaml
```

The initial command runs a synthetic orchestration pass and writes a machine-readable session plan to `output/session_plan.json`.

## Status

**Phase 0 — Domain definition**

The project is conceptually defined. The present codebase establishes interfaces and data contracts before committing to a rendering engine or proprietary dataset.

## Canon

> The tool was made.  
> The domain emerged.  
> The signal appeared.  
> The observations remained.
