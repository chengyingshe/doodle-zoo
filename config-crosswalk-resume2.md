# Resume2 configuration crosswalk

DomainPack configuration remains in `backend/app/world/domain_pack/__init__.py`. Existing values are unchanged; only ownership moved from the animal harness into named configuration.

| Legacy literal / behavior | Configuration key | Candidate value | Notes |
|---|---|---:|---|
| Local destination route threshold `.60` | `ROUTING_NUMBERS.local_route_probability` | `.60` | Preserves random draw ordering and branch behavior. |
| Cross-habitat destination route threshold `.85` | `ROUTING_NUMBERS.visit_route_probability` | `.85` | Preserves scenic fallback branch. |
| Rain post-meal satiety guard `35` | `RAIN_FORAGE_RULE.satiety_threshold` | `35` | Same inclusive comparison. |
| Rain post-meal lower window `60` seconds | `RAIN_FORAGE_RULE.cooldown_seconds` | `60` | `time.time()` semantics unchanged. |
| Rain post-meal upper window `600` seconds | `RAIN_FORAGE_RULE.window_seconds` | `600` | Same strict upper bound. |
| Activity registry duration (not previously explicit) | `ACTIVITY_DURATIONS.<activity>` | `1` | Explicit contract metadata; no existing runtime duration consumer, so behavior is unchanged. |

All registered activities now bind precondition, destination, completion callback, and duration metadata. `ZooPack.validate()` is fail-closed for missing activities, numeric values, callbacks, and durations. `fallback_plan`, `SCENIC_VISIT_ARENAS`, and other module globals remain available for the baseline control probe.

## Audit disposition

* Domain values moved: the five route/rain literals above.
* Explicit activity metadata added: all keys in `ACTIVITY_LABELS`.
* Retained non-domain constants: time conversions, loop/index bounds, SQL limits, and generic geometry/math values remain implementation mechanics; they are not gameplay tuning values and were not changed.
* Remaining domain literals outside this scoped change should be migrated only with a trajectory gate because they occur in workshop, geometry, interaction, and event adapters owned by other task domains.
