# Temporal localization and revisable team maps

The live mapper now distinguishes a robot's local observations from the estimated placement of those observations in the team's coordinate frame. The shared map, current pose, trail, hazards, and home pose all use corrections evaluated at the relevant capture time. The original packet and cloud data remain available for rebuilding the evidence map.

## What changed

The earlier implementation attached one rigid `anchor` to each robot's entire accumulated map. That can correct a hand-placement error, but cannot represent a heading error that changes while the robot moves. It also restricted registration to a window near the entered pose and eventually stopped updating the alignment as assumed drift grew.

`rrv2/sensing/slam.py` adds a centralized SE(2) graph with short temporal submaps. Each submap contributes one pose variable. Motion factors connect successive submaps; verified scan constraints can connect robot coordinate components and close a robot's own spatial revisits. A robot's correction may therefore differ between its opening scan, exploration, and return.

This implementation retains the existing local front-end, including its scan-based translation nudges. The motion factors are summaries of that front-end, not independent raw wheel-encoder measurements. No new external SLAM dependency is required: it uses NumPy and SciPy already used by RRV2.

## Initial placement and observability

`team(..., placement="approximate")` treats entered poses as uncertain starting information. Its placement factor has its own switch, with a lower rejection cost than a verified geometric constraint. A substantially wrong hand-entered hint can therefore lose influence instead of forcing correct geometry out of the graph. The local registration proposal rotates about the source robot's start, so a yaw error does not silently move the translation-search window to the centroid of a distant wall. A global proposal search is available when the local proposal fails.

`placement="unknown"` starts every robot in its own local coordinate frame. It does not reuse the page's nominal 30 cm spacing. A coarse rotation/translation search proposes alignments; geometric checks must establish a common frame. Until then, the robots belong to different components, their observations are not fused into one navigable map, and cross-component positions do not receive finite global precision.

A featureless corridor, repeated maze cells, or maps with no overlap may not determine a unique relative pose. The correct outcome is an unresolved component. Stationary sensing can reveal overlap that is already visible; it cannot identify disjoint unseen places. Additional overlap, a landmark, a robot-to-robot measurement, or a placement observation is then necessary.

## Measurements and rejection checks

The matcher uses clean, near-range returns and view direction. Opposite sides of a thin wall are not forced onto one surface. Points lying well inside the other map's observed free space count against an alignment. Unknown space is neutral.

Before a proposal becomes a graph factor, the implementation checks:

- Search boundaries and competing peaks.
- Sufficient overlap and contradictory free-space evidence.
- Surface normals in two directions. Matching the finite observed ends of two parallel corridor strips does not establish longitudinal position.
- Accumulated validation geometry for inter-robot registration, so a matching local maze patch cannot overrule contradictory observations elsewhere.

Initial registration is refined as its observation window gains new evidence. The refined factor replaces the earlier factor; it is not added as another independent measurement. Later contradictions in corrected observation histories can invalidate an established merge.

Additional inter-robot temporal patch constraints are deliberately deferred. Sparse partial views and material-dependent ranging bias produced plausible but harmful constraints in the development replays. The enabled backend uses verified initial inter-robot constraints and validated within-robot revisit constraints. It does not claim a fully validated general multi-robot loop-closure front-end.

For a compact spatial revisit, two or three adjacent submaps may be combined. This supplies the angular coverage that one sparse six-second fragment can lack. The trigger uses spatial proximity, temporal separation, and compactness; it does not assume that a robot returned home or use a desired final pose. Bundles replace factors sharing their query observations.

## Graph objective and uncertainty

For pose variables `X_i`, the prediction of a relative observation is `X_i^-1 X_j`. Translation residuals and their covariance are expressed in the same reference frame; angular residuals are wrapped. Motion residuals are weighted by an assumed travel- and time-dependent covariance. Scan constraints use a likelihood-derived covariance with explicit minimum noise, transformed from the scan pivot to the appropriate pose origin.

Optional scan factors have a switch `s` between zero and one. Their objective is:

`s² rᵀ Σ⁻¹ r + λ (1 − s)²`.

Thus an inconsistent factor can lose influence. Factors whose switches fall below the acceptance threshold are removed and the graph is solved again with its connected components and gauges recomputed. A failed or nonfinite numerical solve is not published.

The first node of each unresolved component fixes that component's arbitrary coordinate gauge. This does not make the robot's subsequent motion exact. Once components connect, only the shared gauge remains fixed.

Marginal and cross-covariance blocks come from the locally linearized information matrix, including switch variables. Rank-deficient directions receive large uncertainty rather than the zero variance a pseudoinverse would otherwise assign. Current-pose covariance is transported from a graph node through the yaw lever arm and augmented for subsequent travel and elapsed heading drift. Cross-covariance blocks permit a peer controller to avoid counting shared frame uncertainty twice.

These are **conditional, model-based covariance approximations**. The likelihood temperature, measurement floors, slip model, drift model, and correlations still require independent calibration. They are not demonstrated 68% or 95% physical coverage intervals. The map's FREE/OCCUPIED/SUSPECT classes remain a height-aware evidence representation conditional on estimated poses; the code does not marginalize occupancy over every trajectory hypothesis.

## Validation before adopting deformation

Every third 400 ms block, including all sensors in that block, is excluded from graph scan-factor fitting. Reobserved geometry from these blocks checks a proposed temporal deformation against the rigid local trajectory. A candidate does not get credit for making difficult points disappear: a missing directional match receives the full 80 cm matching-range penalty and is counted in the diagnostics. The reference selection uses an earlier sufficiently overlapping observation rather than whichever recent patch already fits best. If the proposed deformation does not improve the check, its temporal factors are disabled and the graph is solved again.

These blocks were still processed by the existing local front-end's translation correction. They are therefore **held out from graph scan fitting, not an independent statistical test set for the entire estimator**. The gate is a geometric regression safeguard. Independent physical ground truth is still required to measure absolute map accuracy, trajectory accuracy, and covariance calibration.

## Rebuilding, replay, and control

`slam_snapshot()` copies immutable log references while the World lock is held. The solver runs outside that lock. `slam_adopt()` records the complete correction event, including temporal knots, covariance, and component membership. `slam_place()` applies that event directly during a recorded replay without recomputing an alignment. `finalize=True` includes the last partial submap when the mission ends.

A correction changes historical observation locations, so the shared evidence map is rebuilt. This can be substantially more expensive than the small graph solve. The mission explicitly holds motor commands before the long locked rebuild. It must not keep renewing an old driving command while a control thread is blocked. Individual-map rendering uses the same corrected geometry and an incremental cache.

The legacy rigid path remains available for ablation. A replay of an old recording without `--slam` reproduces the recorded placement behavior; `--align` recomputes the previous rigid method; `--slam` uses the temporal backend. A replay evaluates estimation on the recorded trajectory. It does not demonstrate the different physical trajectory that a changed exploration policy would have produced.

## References informing this design

- Hess et al., *Real-Time Loop Closure in 2D LIDAR SLAM* (2016): [paper page](https://research.google/pubs/real-time-loop-closure-in-2d-lidar-slam/) and [Cartographer algorithm description](https://google-cartographer-ros.readthedocs.io/en/latest/algo_walkthrough.html). Short local submaps and a global pose graph separate local consistency from accumulated drift.
- Sünderhauf and Protzel, *Switchable Constraints for Robust Pose Graph SLAM* (2012): [author project](https://www.tu-chemnitz.de/etit/proaut/en/research/robustslam.html). Robust graph topology is necessary because a false loop can corrupt otherwise good motion estimates.
- Mangelson et al., *Pairwise Consistent Measurement Set Maximization for Robust Multi-Robot Map Merging* (2018): [author-hosted paper](https://robots.engin.umich.edu/publications/jmangelson-2018a.pdf). Multiple inter-robot hypotheses require consistency checks; an initialization prior is not proof of a match. RRV2 does not claim to implement the full PCM maximum-clique method.
- Tian et al., *Kimera-Multi: Robust, Distributed, Dense Metric-Semantic SLAM for Multi-Robot Systems*: [MIT project](https://acl.mit.edu/projects/distributed-metric-semantic-slam). Robust rejection of perceptual aliases is a central multi-robot SLAM requirement. Its camera-based distributed architecture is not transplanted into these sparse ToF robots.
