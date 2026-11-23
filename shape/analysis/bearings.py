"""Bearings to an IR emitter from its ambient footprint on one ToF sensor, calibrated on the stand.

shape/analysis/stand.py fits a table per robot and sensor from the stand trials (fit_calibration), checks it
on the validation trials (evaluate_calibration) and writes it next to the run's figures. estimate_bearing
falls back to the zone geometry alone outside what the stand covered.

Stand-calibrated angular measurements from a source's ambient footprint.

Angles are in the SENSOR frame (x forward, y left, z up): azimuth=atan2(y,x)
and elevation=atan2(z,x). These are two projected angles, with ray proportional
to [1,tan(azimuth),tan(elevation)], matching pointcloud.zone_rays; elevation here
is not spherical elevation at nonzero azimuth. Raw row controls horizontal
angle and column controls vertical angle. No distance return is associated
with the ambient source.

Stand uncertainties are one-standard-deviation inputs, not manufacturing
tolerances or confidence bounds. A fractional distance error must be converted
to that convention by the experimenter. Calibration validation leaves complete
angular locations out; it is cross-validation, not independent physical truth.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path

import numpy as np


SCHEMA = "rrv2.marker_bearing_calibration.v1"
BUNDLE_SCHEMA = "rrv2.marker_calibration_bundle.v1"
PITCH_RAD = math.radians(45. / 8)
NOMINAL_SIGMA_RAD = PITCH_RAD / math.sqrt(12)


def _number(value, name, *, minimum=None, maximum=None):
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(value) or (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise ValueError(f"{name} is out of range")
    return value


def _footprint(value):
    a = np.asarray(value, dtype=float)
    if a.shape != (64,) or not np.isfinite(a).all() or (a < 0).any() or a.sum() <= 0:
        raise ValueError("footprint must contain 64 finite nonnegative values with positive sum")
    return a


def stand_uncertainty(distance_m: float, distance_fraction_sigma: float = 0.,
                      azimuth_sigma_deg: float = 0., elevation_sigma_deg: float = 0.,
                      center_offset_sigma_m: float = 0., azimuth_deg: float = 0.,
                      elevation_deg: float = 0., distance_kind: str = "radial") -> dict:
    """Propagate surveyed stand labels to a 3-D position and angular error floor.

    ``radial`` distance is from the optical center to the LED. ``axial`` is the
    sensor-frame forward coordinate. The independent center-offset input is a
    conservative isotropic one-sigma placement uncertainty. These quantities are
    reference-label uncertainties; they are not inferred sensor range accuracy.
    """
    d = _number(distance_m, "distance_m", minimum=1e-6)
    frac = _number(distance_fraction_sigma, "distance_fraction_sigma", minimum=0, maximum=1)
    sa = math.radians(_number(azimuth_sigma_deg, "azimuth_sigma_deg", minimum=0, maximum=90))
    se = math.radians(_number(elevation_sigma_deg, "elevation_sigma_deg", minimum=0, maximum=90))
    center = _number(center_offset_sigma_m, "center_offset_sigma_m", minimum=0)
    a = math.radians(_number(azimuth_deg, "azimuth_deg", minimum=-85, maximum=85))
    e = math.radians(_number(elevation_deg, "elevation_deg", minimum=-85, maximum=85))
    if distance_kind == "radial":
        ray = np.array([1., math.tan(a), math.tan(e)])
        length = np.linalg.norm(ray)
        direction = ray / length
        position = d * direction
        tangent = (np.eye(3) - np.outer(direction, direction)) / length
        J = np.column_stack((direction, d*tangent @ np.array([0., 1/math.cos(a)**2, 0.]),
                             d*tangent @ np.array([0., 0., 1/math.cos(e)**2])))
    elif distance_kind == "axial":
        position = np.array([d, d * math.tan(a), d * math.tan(e)])
        J = np.array([[1., 0., 0.], [math.tan(a), d / math.cos(a)**2, 0.],
                      [math.tan(e), 0., d / math.cos(e)**2]])
    else:
        raise ValueError("distance_kind must be radial or axial")
    covariance = J @ np.diag([(d*frac)**2, sa*sa, se*se]) @ J.T + np.eye(3) * center**2
    center_a = center / math.hypot(position[0], position[1])
    center_e = center / math.hypot(position[0], position[2])
    return dict(distance_m=d, distance_sigma_m=d*frac, distance_kind=distance_kind,
                sensor_position_m=position.tolist(), sensor_position_covariance_m2=covariance.tolist(),
                sigma_az_rad=math.hypot(sa, center_a), sigma_el_rad=math.hypot(se, center_e),
                uncertainty_convention="one_standard_deviation", assumptions="independent label errors and isotropic center offset")


def _nominal(value) -> dict:
    a = _footprint(value)
    weights = a / a.sum()
    rows, cols = np.divmod(np.arange(64), 8)
    az = (rows - 3.5) * PITCH_RAD
    el = (3.5 - cols) * PITCH_RAD
    # Centroid is a direction initializer. Spread is retained rather than
    # divided by a fictitious number of independent pixels.
    mean_a, mean_e = float(weights @ az), float(weights @ el)
    sigma_a = max(NOMINAL_SIGMA_RAD, math.sqrt(float(weights @ (az - mean_a)**2)))
    sigma_e = max(NOMINAL_SIGMA_RAD, math.sqrt(float(weights @ (el - mean_e)**2)))
    support = np.flatnonzero(a >= .05 * a.max())
    edge_az = any(z//8 in (0, 7) for z in support)
    edge_el = any(z%8 in (0, 7) for z in support)
    quality = ["nominal_zone_geometry", "uncalibrated_angular_response"]
    if edge_az or edge_el:
        quality.append("field_edge")
    if edge_az:
        sigma_a = max(sigma_a, PITCH_RAD)
    if edge_el:
        sigma_e = max(sigma_e, PITCH_RAD)
    if len(support) > 24:
        quality.append("broad_spatial_footprint")
    return dict(azimuth_rad=mean_a, elevation_rad=mean_e, sigma_az_rad=sigma_a, sigma_el_rad=sigma_e,
                systematic_sigma_az_rad=sigma_a, systematic_sigma_el_rad=sigma_e,
                calibrated=False, calibrated_axes=[], support_zones=[int(z) for z in support],
                quality=quality, calibration_id=None, response_residual=None,
                uncertainty_kind="conservative_nominal_zone_floor")


def _simplex(v):
    u = np.sort(v)[::-1]
    css = np.cumsum(u) - 1
    good = np.flatnonzero(u - css / np.arange(1, len(v)+1) > 0)
    theta = css[good[-1]] / (good[-1]+1)
    return np.maximum(v - theta, 0.)


def _interpolate(query, footprints, angles, count=4):
    # Positive convex mixtures avoid extrapolating an unmeasured angular PSF.
    dist = np.linalg.norm(np.sqrt(footprints) - np.sqrt(query)[None, :], axis=1) / math.sqrt(2)
    selected = np.argsort(dist, kind="stable")[:min(count, len(dist))]
    exact = np.flatnonzero(dist <= 1e-9)
    if len(exact):
        selected = exact
        weights = np.ones(len(exact)) / len(exact)
    else:
        A = footprints[selected].T
        weights = 1. / np.maximum(dist[selected], 1e-8)**2
        weights /= weights.sum()
        lipschitz = max(float(np.linalg.norm(A, 2)**2), 1e-8)
        for _ in range(45):
            updated = _simplex(weights - A.T @ (A @ weights - query) / lipschitz)
            if np.linalg.norm(updated - weights) < 1e-8:
                break
            weights = updated
    prediction = weights @ angles[selected]
    residual = float(np.linalg.norm(weights @ footprints[selected] - query))
    return prediction, selected, weights, residual, float(dist.min())


def _normalize_sample(sample, robot_id, sensor, min_peak):
    if not isinstance(sample, dict):
        raise ValueError("each calibration sample must be an object")
    if not (sample.get("single_emitter") is True or sample.get("emitter_count") == 1):
        raise ValueError("calibration requires explicit single_emitter=true or emitter_count=1")
    if sample.get("emitter_count", 1) != 1 or sample.get("mixed", False):
        raise ValueError("mixed-emitter trials cannot calibrate a point-source response")
    if "robot_id" in sample and str(sample["robot_id"]) != str(robot_id):
        raise ValueError("calibration sample robot_id does not match")
    if "sensor" in sample and int(sample["sensor"]) != int(sensor):
        raise ValueError("calibration sample sensor does not match")
    raw = _footprint(sample.get("footprint", sample.get("bearing_footprint")))
    if raw.max() < min_peak:
        raise ValueError(f"calibration footprint peak is below {min_peak:g} kcps/SPAD")
    az = _number(sample.get("azimuth_deg"), "azimuth_deg", minimum=-85, maximum=85)
    el = _number(sample.get("elevation_deg"), "elevation_deg", minimum=-85, maximum=85)
    fallback = math.degrees(NOMINAL_SIGMA_RAD)
    common = sample.get("angular_sigma_deg", fallback)
    sigma_a = _number(sample.get("azimuth_sigma_deg", common), "azimuth_sigma_deg", minimum=0, maximum=90)
    sigma_e = _number(sample.get("elevation_sigma_deg", common), "elevation_sigma_deg", minimum=0, maximum=90)
    d = sample.get("distance_m")
    frac = sample.get("distance_fraction_sigma", 0.)
    stand = None
    if d is not None:
        stand = stand_uncertainty(d, frac, sigma_a, sigma_e, sample.get("center_offset_sigma_m", 0.),
                                  az, el, sample.get("distance_kind", "radial"))
        sigma_a, sigma_e = math.degrees(stand["sigma_az_rad"]), math.degrees(stand["sigma_el_rad"])
    else:
        _number(frac, "distance_fraction_sigma", minimum=0, maximum=1)
    return dict(footprint=(raw/raw.sum()).tolist(), peak=float(raw.max()), azimuth_deg=az, elevation_deg=el,
                azimuth_sigma_deg=sigma_a, elevation_sigma_deg=sigma_e,
                uncertainty_supplied=("angular_sigma_deg" in sample or "azimuth_sigma_deg" in sample),
                distance_m=None if d is None else float(d), distance_fraction_sigma=float(frac),
                trial_id=str(sample.get("trial_id", "")), stand=stand)


def fit_calibration(samples, robot_id, sensor, *, min_peak=50.) -> dict:
    """Fit an empirical angular-response table from certified single-source trials.

    A sample is {footprint:[64], azimuth_deg, elevation_deg, single_emitter:true,
    angular_sigma_deg, distance_m, distance_fraction_sigma, robot_id, sensor}.
    Separate azimuth_sigma_deg/elevation_sigma_deg and center_offset_sigma_m may
    be supplied. All trial footprints must be positive ON-minus-OFF differences.
    At least three distinct angular locations are required; an azimuth-only sweep
    calibrates azimuth only, preserving nominal elevation uncertainty.
    """
    robot_id = str(robot_id)
    if not robot_id or isinstance(sensor, bool) or int(sensor) != sensor or not 0 <= int(sensor) <= 255:
        raise ValueError("robot_id and integer sensor are required")
    min_peak = _number(min_peak, "min_peak", minimum=0.)
    source = list(samples)
    if not 3 <= len(source) <= 5000:
        raise ValueError("calibration requires 3 to 5000 samples")
    cleaned = [_normalize_sample(s, robot_id, int(sensor), min_peak) for s in source]
    angles = np.radians([[s["azimuth_deg"], s["elevation_deg"]] for s in cleaned])
    keys = [(round(s["azimuth_deg"], 6), round(s["elevation_deg"], 6)) for s in cleaned]
    locations = sorted(set(keys))
    if len(locations) < 3:
        raise ValueError("calibration requires at least three distinct angular locations")
    footprints = np.array([s["footprint"] for s in cleaned])
    errors = []
    residuals = []
    for index in range(len(cleaned)):
        keep = np.array([k != keys[index] for k in keys])
        if keep.sum() < 2:
            continue
        pred, _, _, residual, _ = _interpolate(footprints[index], footprints[keep], angles[keep])
        errors.append(pred - angles[index]); residuals.append(residual)
    errors = np.array(errors)
    if not len(errors):
        raise ValueError("calibration needs enough independent angular locations for validation")
    rms = np.sqrt(np.mean(errors**2, axis=0))
    spans = np.ptp(angles, axis=0)
    axes = [name for i, name in enumerate(("azimuth", "elevation")) if spans[i] >= math.radians(1.)]
    # Bounded temporary memory even for a large collection of stand repeats.
    root = np.sqrt(footprints)
    nearest = []
    for start in range(0, len(root), 128):
        squared = np.maximum(0., 1. - root[start:start+128] @ root.T)
        squared[squared < 1e-14] = np.inf
        nearest.extend(np.sqrt(squared.min(axis=1)))
    nearest = np.array(nearest)
    finite = nearest[np.isfinite(nearest)]
    response_limit = max(.08, min(.6, 1.5 * float(np.percentile(finite, 75)))) if len(finite) else .08
    model = dict(schema=SCHEMA, robot_id=robot_id, sensor=int(sensor), samples=cleaned,
                 calibrated_axes=axes, response_distance_limit=response_limit,
                 validation=dict(method="leave_angular_location_out", sample_count=len(cleaned), location_count=len(locations),
                                 validation_count=len(errors), azimuth_rms_rad=float(rms[0]), elevation_rms_rad=float(rms[1]),
                                 azimuth_p90_abs_rad=float(np.percentile(np.abs(errors[:,0]),90)),
                                 elevation_p90_abs_rad=float(np.percentile(np.abs(errors[:,1]),90)),
                                 response_residual_p90=float(np.percentile(residuals,90)),
                                 independent_ground_truth=False),
                 angular_convention="projected: azimuth=atan2(y,x), elevation=atan2(z,x)",
                 assumptions=["stationary single emitter", "same optics and acquisition settings",
                              "unknown intensity removed by footprint normalization",
                              "label errors are standard deviations; validation is cross-validation"])
    model["calibration_id"] = hashlib.sha256(json.dumps(model, sort_keys=True, allow_nan=False).encode()).hexdigest()[:16]
    return model


@dataclass(frozen=True)
class BearingCalibration:
    model: dict

    def __post_init__(self):
        _validate_model(self.model)

    @classmethod
    def from_dict(cls, model):
        return cls(model)

    @classmethod
    def load(cls, path, robot_id=None, sensor=None):
        return cls(load_calibration(path, robot_id, sensor))

    def to_dict(self):
        return json.loads(json.dumps(self.model, allow_nan=False))

    def save(self, path):
        save_calibration(self.model, path)

    def estimate(self, footprint):
        return estimate_bearing(footprint, self.model)


def _validate_model(model):
    if not isinstance(model, dict) or model.get("schema") != SCHEMA:
        raise ValueError(f"calibration schema must be {SCHEMA}")
    if (not model.get("robot_id") or not isinstance(model.get("sensor"), int)
            or isinstance(model["sensor"], bool) or not 0 <= model["sensor"] <= 255):
        raise ValueError("calibration robot_id and sensor are required")
    samples = model.get("samples")
    if not isinstance(samples, list) or not 3 <= len(samples) <= 5000:
        raise ValueError("calibration samples are missing")
    for s in samples:
        _footprint(s.get("footprint"))
        for key in ("azimuth_deg", "elevation_deg"):
            _number(s.get(key), key, minimum=-85, maximum=85)
        for key in ("azimuth_sigma_deg", "elevation_sigma_deg"):
            _number(s.get(key), key, minimum=0, maximum=90)
    validation = model.get("validation", {})
    axes = model.get("calibrated_axes")
    if not isinstance(axes, list) or len(set(axes)) != len(axes) or any(a not in ("azimuth", "elevation") for a in axes):
        raise ValueError("calibrated_axes must list measured angular axes")
    for key in ("azimuth_rms_rad", "elevation_rms_rad"):
        _number(validation.get(key), key, minimum=0)
    _number(model.get("response_distance_limit"), "response_distance_limit", minimum=0, maximum=1)
    json.dumps(model, allow_nan=False)


def estimate_bearing(footprint, calibration=None) -> dict:
    """Return a sensor-frame angular observation; no range is inferred.

    Outside calibrated response support, returns an explicitly uncalibrated
    nominal estimate. Only axes actually swept on the stand are calibrated.
    The uncertainty floor includes held-out-location residuals and stand-label
    errors; it is not asserted to have a measured 68% or 95% coverage.
    """
    raw = _footprint(footprint)
    nominal = _nominal(raw)
    if calibration is None:
        return nominal
    model = calibration.model if isinstance(calibration, BearingCalibration) else calibration
    _validate_model(model)
    samples = model["samples"]
    footprints = np.array([s["footprint"] for s in samples])
    footprints /= footprints.sum(axis=1)[:,None]
    angles = np.radians([[s["azimuth_deg"], s["elevation_deg"]] for s in samples])
    pred, selected, weights, residual, distance = _interpolate(raw/raw.sum(), footprints, angles)
    nominal["calibration_id"] = model.get("calibration_id")
    nominal["response_residual"] = residual
    nominal["response_distance"] = distance
    if distance > model["response_distance_limit"] or len(nominal["support_zones"]) > 24:
        nominal["quality"].append("outside_calibration_response_support")
        return nominal
    axes = model.get("calibrated_axes", [])
    nominal["quality"] = [q for q in nominal["quality"] if q not in ("nominal_zone_geometry", "uncalibrated_angular_response")]
    nominal["quality"].append("empirical_response_calibration")
    for axis, i, mean_key, sigma_key in (("azimuth",0,"azimuth_rad","sigma_az_rad"),
                                       ("elevation",1,"elevation_rad","sigma_el_rad")):
        if axis not in axes:
            nominal["quality"].append(f"{axis}_not_calibrated")
            continue
        label = np.radians([samples[j][f"{axis}_sigma_deg"] for j in selected])
        # Label uncertainty includes shared stand error and is not shrunk by
        # treating neighboring calibration samples as independent repetitions.
        label_variance = float(weights @ label**2)
        between = float(weights @ (angles[selected,i] - pred[i])**2)
        validated = float(model["validation"][f"{axis}_rms_rad"])
        nominal[mean_key] = float(pred[i])
        nominal[sigma_key] = max(math.radians(.25), math.sqrt(validated**2 + label_variance + between * min(1., 4*residual)))
    nominal["calibrated_axes"] = list(axes)
    nominal["calibrated"] = bool(axes)
    nominal["uncertainty_kind"] = "stand_labels_plus_leave_location_out_error_floor"
    # No repeat-observation noise decomposition has been measured. Conservatively
    # retain the entire uncertainty as shared rather than averaging it away.
    nominal["systematic_sigma_az_rad"] = nominal["sigma_az_rad"]
    nominal["systematic_sigma_el_rad"] = nominal["sigma_el_rad"]
    nominal["calibration_neighbors"] = [int(j) for j in selected]
    return nominal


def evaluate_calibration(samples, calibration, *, min_peak=50.) -> dict:
    """Evaluate explicit held-out stand records without adding them to the fit.

    The caller must keep these trials out of ``fit_calibration``. Their stand
    labels remain uncertain references, not independent camera ground truth.
    Results include fallback observations, with calibrated_count kept separate.
    """
    model = calibration.model if isinstance(calibration, BearingCalibration) else calibration
    _validate_model(model)
    source = list(samples)
    if not source:
        raise ValueError("held-out evaluation needs at least one sample")
    minimum = _number(min_peak, "min_peak", minimum=0.)
    rows = []
    for sample in source:
        clean = _normalize_sample(sample, model["robot_id"], model["sensor"], minimum)
        estimate = estimate_bearing(clean["footprint"], model)
        true_a, true_e = math.radians(clean["azimuth_deg"]), math.radians(clean["elevation_deg"])
        da, de = estimate["azimuth_rad"] - true_a, estimate["elevation_rad"] - true_e
        # Great-circle separation is valid beyond the small-angle approximation.
        truth_ray = np.array([1., math.tan(true_a), math.tan(true_e)])
        estimate_ray = np.array([1., math.tan(estimate["azimuth_rad"]), math.tan(estimate["elevation_rad"])])
        cosine = float(truth_ray @ estimate_ray / (np.linalg.norm(truth_ray)*np.linalg.norm(estimate_ray)))
        rows.append(dict(trial_id=clean["trial_id"], predicted_azimuth_rad=estimate["azimuth_rad"],
                         predicted_elevation_rad=estimate["elevation_rad"], true_azimuth_rad=true_a,
                         true_elevation_rad=true_e, azimuth_error_rad=da, elevation_error_rad=de,
                         angular_error_rad=math.acos(max(-1., min(1., cosine))),
                         calibrated=estimate["calibrated"], calibrated_axes=estimate["calibrated_axes"],
                         sigma_az_rad=estimate["sigma_az_rad"], sigma_el_rad=estimate["sigma_el_rad"],
                         quality=estimate["quality"]))
    angular = np.array([r["angular_error_rad"] for r in rows])
    az = np.array([r["azimuth_error_rad"] for r in rows])
    el = np.array([r["elevation_error_rad"] for r in rows])
    return dict(method="held_out_stand_labels", sample_count=len(rows),
                calibrated_count=sum(r["calibrated"] for r in rows),
                azimuth_rms_rad=float(np.sqrt(np.mean(az**2))), elevation_rms_rad=float(np.sqrt(np.mean(el**2))),
                median_angular_error_rad=float(np.median(angular)), p90_angular_error_rad=float(np.percentile(angular,90)),
                calibration_id=model.get("calibration_id"), independent_ground_truth=False, errors=rows)


def load_calibration(path, robot_id=None, sensor=None) -> dict:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(value, dict) and value.get("schema") == BUNDLE_SCHEMA:
        models = value.get("calibrations", [])
        found = [m for m in models if (robot_id is None or str(m.get("robot_id")) == str(robot_id))
                 and (sensor is None or m.get("sensor") == int(sensor))]
        if len(found) != 1:
            raise ValueError("select exactly one robot_id/sensor calibration from the bundle")
        value = found[0]
    _validate_model(value)
    if robot_id is not None and str(value["robot_id"]) != str(robot_id):
        raise ValueError("calibration belongs to a different robot")
    if sensor is not None and value["sensor"] != int(sensor):
        raise ValueError("calibration belongs to a different sensor")
    return value


def save_calibration(calibration, path):
    model = calibration.model if isinstance(calibration, BearingCalibration) else calibration
    _validate_model(model)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.name + ".tmp")
    temp.write_text(json.dumps(model, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(destination)
