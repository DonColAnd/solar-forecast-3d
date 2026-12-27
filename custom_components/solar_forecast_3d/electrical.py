"""Optional datasheet-aware string/inverter estimate; never writes hardware.

A three-substring, piecewise-linear I-V approximation with temperature and
irradiance-dependent STC points. This is intentionally not an identified
single-diode/device firmware model. All unknown inverter losses are explicit.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict, field
import math
import re
import numpy as np

K_B_OVER_Q = 8.617333262e-5  # volts/kelvin
GROUPS = 3
_ID = re.compile(r"[A-Za-z0-9_-]{1,24}\Z")


def number(value, low, high, name):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not low <= value <= high):
        raise ValueError(f"Invalid electrical value: {name}")
    return float(value)


def integer(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"Invalid electrical value: {name}")
    return value


def name_value(value, name):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise ValueError(f"Invalid electrical value: {name}")
    return value.strip()


@dataclass(frozen=True)
class ModuleSpec:
    model: str
    vmp: float
    voc: float
    imp: float
    isc: float
    alpha_isc_pct: float
    beta_voc_pct: float
    gamma_pmp_pct: float
    cells_series: int
    noct_c: float
    diode_ideality: float = 1.2
    bypass_drop_v: float = .5
    beta_vmp_pct: float | None = None

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Module datasheet required")
        d = data
        model = name_value(d.get("model"), "module model")
        vmp = number(d.get("vmp"), 10, 100, "Vmp")
        voc = number(d.get("voc"), 10, 150, "Voc")
        imp = number(d.get("imp"), .2, 40, "Imp")
        isc = number(d.get("isc"), .2, 50, "Isc")
        if not (vmp < voc and .5 < vmp / voc < .98 and imp < isc and .5 < imp / isc < .999):
            raise ValueError("Datasheet must satisfy Voc > Vmp and Isc > Imp, with plausible ratios")
        return cls(model, vmp, voc, imp, isc,
                   number(d.get("alpha_isc_pct"), -.2, .3, "Isc temperature coefficient (%/°C)"),
                   number(d.get("beta_voc_pct"), -.8, -.05, "Voc temperature coefficient (%/°C)"),
                   number(d.get("gamma_pmp_pct"), -.9, -.05, "Pmp temperature coefficient (%/°C)"),
                   integer(d.get("cells_series"), 24, 144, "electrically series-connected cells"),
                   number(d.get("noct_c"), 25, 65, "NOCT/NMOT"),
                   number(d.get("diode_ideality", 1.2), 1, 2, "diode ideality"),
                   number(d.get("bypass_drop_v", .5), .1, 1.5, "bypass diode drop"),
                   None if d.get("beta_vmp_pct") is None else
                   number(d["beta_vmp_pct"], -.9, -.05, "Vmp temperature coefficient (%/°C)"))

    @property
    def wp(self):
        return self.vmp * self.imp

    def block_iv(self, irradiance, ambient):
        """Return (..., 3, 5) = Vmp, Voc, Imp, Isc, bypass drop for each group.

        G-dependent voltage follows n*N*k*T/q*ln(G/G_STC); current scales with
        irradiance. If beta_Vmp is absent, gamma_Pmp - alpha_Isc is documented
        as an approximation (Imp coefficient assumed alpha_Isc). NOCT is a
        simple temperature proxy; no wind-dependent cell temperature claimed.
        """
        g = np.maximum(0., np.asarray(irradiance, dtype=float))
        tc = np.clip(np.asarray(ambient) + (self.noct_c - 20.) / 800. * g, -60., 100.)
        dt = tc - 25.
        frac = g / 1000.
        log_g = np.log(np.maximum(frac, 1e-12))
        dv = self.diode_ideality * self.cells_series * K_B_OVER_Q * (tc + 273.15) * log_g
        beta_m = self.beta_vmp_pct if self.beta_vmp_pct is not None else self.gamma_pmp_pct - self.alpha_isc_pct
        voc = np.maximum(0., self.voc * (1. + self.beta_voc_pct / 100. * dt) + dv)
        vmp = np.clip(self.vmp * (1. + beta_m / 100. * dt) + dv, 0., voc * .995)
        isc = self.isc * frac * np.maximum(0., 1. + self.alpha_isc_pct / 100. * dt)
        imp = np.minimum(isc * .999, self.imp * frac * np.maximum(0., 1. + self.alpha_isc_pct / 100. * dt))
        voc = np.where(g > 0, voc, 0.)
        vmp = np.where(g > 0, vmp, 0.)
        return np.stack((vmp / GROUPS, voc / GROUPS, imp, isc,
                         np.full_like(g, self.bypass_drop_v)), axis=-1)


@dataclass(frozen=True)
class InverterSpec:
    model: str
    mppt_count: int
    start_v: float
    mppt_min_v: float
    mppt_max_v: float
    max_dc_v: float
    rated_min_v: float
    rated_max_v: float
    max_current_a: float
    max_isc_a: float
    max_strings_per_mppt: int
    nominal_ac_w: float
    efficiency_pct: float
    dc_loss_pct: float
    auxiliary_w: float
    start_power_w: float
    stop_power_w: float
    efficiency_curve: tuple[tuple[float, float], ...] = ()
    # Optional per-MPPT current/short circuit/string limits, e.g. asymmetric inverter.
    tracker_overrides: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("Inverter data required")
        d = data
        bounds = dict(start_v=(1, 1500), mppt_min_v=(1, 1500), mppt_max_v=(1, 1700),
                      max_dc_v=(1, 1800), rated_min_v=(1, 1500), rated_max_v=(1, 1700),
                      max_current_a=(.1, 200), max_isc_a=(.1, 300),
                      nominal_ac_w=(50, 100000), efficiency_pct=(50, 100),
                      dc_loss_pct=(0, 20), auxiliary_w=(0, 500),
                      start_power_w=(0, 2000), stop_power_w=(0, 2000))
        v = {k: number(d.get(k), *lim, k) for k, lim in bounds.items()}
        if not (v["mppt_min_v"] <= v["start_v"] <= v["max_dc_v"]
                and v["mppt_min_v"] < v["mppt_max_v"] <= v["max_dc_v"]
                and v["mppt_min_v"] <= v["rated_min_v"] <= v["rated_max_v"] <= v["mppt_max_v"]
                and v["max_current_a"] <= v["max_isc_a"]
                and v["stop_power_w"] <= v["start_power_w"] < v["nominal_ac_w"]):
            raise ValueError("Invalid inverter voltage/current/start-stop ordering")
        count = integer(d.get("mppt_count"), 1, 16, "inverter MPPT count")
        max_strings = integer(d.get("max_strings_per_mppt"), 1, 16, "strings per MPPT")
        curve = d.get("efficiency_curve", [])
        if not isinstance(curve, (list, tuple)) or len(curve) > 16:
            raise ValueError("Invalid inverter efficiency curve")
        points = []
        for point in curve:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise ValueError("Efficiency curve must contain [load %, efficiency %] pairs")
            points.append((number(point[0], 0, 200, "load %"), number(point[1], 0, 100, "efficiency %")))
        if points and (len(points) < 2 or any(a[0] >= b[0] for a, b in zip(points, points[1:]))):
            raise ValueError("Efficiency curve needs increasing load points")
        overrides = d.get("tracker_overrides", {})
        if not isinstance(overrides, dict):
            raise ValueError("Invalid MPPT overrides")
        result = {}
        for key, entry in overrides.items():
            if key not in {str(i) for i in range(1, count+1)} or not isinstance(entry, dict):
                raise ValueError("Invalid MPPT override")
            cur = number(entry.get("max_current_a", v["max_current_a"]), .1, 200, "MPPT current")
            isc = number(entry.get("max_isc_a", v["max_isc_a"]), .1, 300, "MPPT short-circuit current")
            if cur > isc:
                raise ValueError("MPPT current must not exceed its short-circuit rating")
            result[key] = {"max_current_a": cur, "max_isc_a": isc,
                           "max_strings_per_mppt": integer(entry.get("max_strings_per_mppt", max_strings), 1, 16, "MPPT strings")}
        return cls(model=name_value(d.get("model"), "inverter model"), mppt_count=count,
                   max_strings_per_mppt=max_strings, efficiency_curve=tuple(points),
                   tracker_overrides=result, **v)

    def limits(self, tracker):
        return self.tracker_overrides.get(str(tracker), {
            "max_current_a": self.max_current_a, "max_isc_a": self.max_isc_a,
            "max_strings_per_mppt": self.max_strings_per_mppt})

    def efficiency(self, dc_w):
        if not self.efficiency_curve:
            return self.efficiency_pct / 100.
        xp, yp = np.asarray(self.efficiency_curve).T
        return float(np.interp(100. * dc_w / self.nominal_ac_w, xp, yp)) / 100.


@dataclass(frozen=True)
class ElectricalConfig:
    default_module: ModuleSpec
    inverter: InverterSpec
    module_overrides: dict[str, ModuleSpec] = field(default_factory=dict)
    confirmed: bool = True

    @classmethod
    def from_dict(cls, data, modules, mppt_count):
        if not isinstance(data, dict) or data.get("confirmed") is not True:
            raise ValueError("Confirm the module and inverter datasheet inputs before enabling the model")
        base = ModuleSpec.from_dict(data.get("default_module"))
        inverter = InverterSpec.from_dict(data.get("inverter"))
        if mppt_count != inverter.mppt_count:
            raise ValueError("Configured MPPT count must match the inverter profile")
        raw = data.get("module_overrides", {})
        if not isinstance(raw, dict) or not set(raw) <= {m.id for m in modules}:
            raise ValueError("Module override references an unknown module")
        overrides = {k: ModuleSpec.from_dict(v) for k, v in raw.items()}
        groups = {}
        for m in modules:
            if m.mode != "series":
                raise ValueError("Datasheet-aware model currently supports conventional strings only; use the existing model for optimizers or microinverters")
            spec = overrides.get(m.id, base)
            if abs(spec.wp - m.wp) > max(3., .03 * m.wp):
                raise ValueError(f"{m.id}: Vmp × Imp does not match configured Wp (±3% tolerance)")
            groups.setdefault(m.mppt, set()).add(m.string)
        for tracker, strings in groups.items():
            if len(strings) > inverter.limits(tracker)["max_strings_per_mppt"]:
                raise ValueError(f"MPPT {tracker}: too many parallel strings for this profile")
        return cls(base, inverter, overrides)

    def module(self, module_id):
        return self.module_overrides.get(module_id, self.default_module)

    def as_json(self):
        return asdict(self)


def block_voltage(blocks, currents):
    """Continuous three-segment I-V curve incl. bypass knee.

    blocks[..., 5], currents one-dimensional; returned current × block shape.
    A completely dark substring has zero open-circuit voltage and is bypassed
    if series current flows. Diode knee width is numerical, not a fitting claim.
    """
    vm, vo, im, isc, drop = np.asarray(blocks).reshape(-1, 5).T
    i = np.asarray(currents, dtype=float).reshape(-1, 1)
    first = vo - (vo - vm) * i / np.maximum(im, 1e-9)
    second = vm * (isc - i) / np.maximum(isc - im, 1e-9)
    knee = -drop * np.clip((i - isc) / np.maximum(.001 * isc, 1e-5), 0., 1.)
    result = np.where(i <= im, first, np.where(i <= isc, second, knee))
    return np.where((i == 0) & (isc == 0), 0., result)


def block_mpp(blocks):
    """Maximum of each nonnegative linear segment (not only the STC knee)."""
    vm, vo, im, isc, _ = np.moveaxis(np.asarray(blocks), -1, 0)
    # P = I*(b+aI), vertex within each segment or a segment endpoint.
    s1 = (vo-vm)/np.maximum(im, 1e-12)
    s2 = vm/np.maximum(isc-im, 1e-12)
    i1 = np.clip(vo/(2.*np.maximum(s1, 1e-12)), 0., im)
    i2 = np.clip(isc/2., im, isc)
    return np.maximum.reduce((vm*im, i1*np.maximum(0., vo-s1*i1),
                             i2*np.maximum(0., s2*(isc-i2))))


@dataclass
class StringCurve:
    modules: tuple[str, ...]
    blocks: np.ndarray
    current: np.ndarray
    voltage: np.ndarray

    @classmethod
    def build(cls, modules, iv):
        blocks = np.stack([iv[m.id] for m in modules])
        flat = blocks.reshape(-1, 5)
        im, isc = flat[:, 2], flat[:, 3]
        knee = isc + np.maximum(.001 * isc, 1e-5)
        amps = np.unique(np.r_[0., im, isc, knee])
        voltage = block_voltage(flat, amps).sum(axis=1)
        # Each segment is monotone, so interpolation gives the true solution
        # of this piecewise-linear model (bypass knee continuity retained).
        return cls(tuple(m.id for m in modules), blocks, amps, voltage)

    @property
    def voc(self):
        return max(0., float(self.voltage[0]))

    def amps(self, voltage):
        return np.interp(voltage, self.voltage[::-1], self.current[::-1],
                         left=self.current[-1], right=0.)

    def contributions(self, voltage, current):
        if voltage <= 0 or current <= 0:
            return {k: 0. for k in self.modules}, 0
        b = block_voltage(self.blocks, [current]).reshape(len(self.modules), GROUPS)
        positive = np.maximum(0., b.sum(axis=1)*current)
        total = positive.sum()
        target = min(current*voltage, float(total))
        alloc = positive*(target/total) if total > 0 else positive
        bypassed = int(np.sum(b < -1e-5))
        return dict(zip(self.modules, map(float, alloc))), bypassed


@dataclass(frozen=True)
class OperatingPoint:
    voltage: float = 0.
    current: float = 0.
    power: float = 0.


def operate(curves, minimum=0., maximum=math.inf, current_limit=math.inf):
    """Optimize exact piecewise-quadratic P(V) over shared tracker voltage.

    Test every voltage breakpoint, current-limit intersection, and the
    stationary point of each linear-current interval. This searches multiple
    local peaks from bypasses, without assuming the firmware always finds one.
    """
    voc = max((c.voc for c in curves), default=0.)
    lo, hi = max(0., minimum), min(maximum, voc)
    if hi <= 0 or hi < lo:
        return OperatingPoint()
    points = np.unique(np.r_[lo, hi, *(np.clip(c.voltage, lo, hi) for c in curves)])
    total_i = sum(c.amps(points) for c in curves)
    candidates = list(points)
    for a, b, ia, ib in zip(points[:-1], points[1:], total_i[:-1], total_i[1:]):
        if b <= a:
            continue
        slope = (ib-ia)/(b-a)
        if slope < -1e-14:
            intercept = ia - slope*a
            vertex = -intercept/(2*slope)
            if a < vertex < b:
                candidates.append(vertex)
            if ib < current_limit < ia:
                candidates.append(a+(current_limit-ia)/slope)
    v = np.unique(candidates)
    i = sum(c.amps(v) for c in curves)
    p = np.where(i <= current_limit+1e-8, np.maximum(0., v*i), 0.)
    k = int(np.argmax(p))
    if p[k] <= 0:
        return OperatingPoint()
    return OperatingPoint(float(v[k]), float(i[k]), float(p[k]))


class ElectricalSimulator:
    """One inverter, multiple MPPTs; chronological global startup hysteresis."""

    def __init__(self, layout):
        self.profile = layout.electrical.inverter
        self.groups = {}
        for m in layout.modules:
            self.groups.setdefault(m.mppt, {}).setdefault(m.string, []).append(m)
        self.on = False

    def step(self, iv, daylight, ac_limit_w=None):
        inv = self.profile
        summaries, curves_by_tracker = {}, {}
        active_possible = 0.
        for tracker, strings in self.groups.items():
            curves = [StringCurve.build(ms, iv) for ms in strings.values()]
            l = inv.limits(tracker)
            voc = max(c.voc for c in curves)
            # Absolute DC max is a safety/nameplate bound; warn, don't infer
            # safe operation from clipping. Isc is a design-rating flag only.
            isc = float(sum(c.amps(0.) for c in curves))
            free = operate(curves)
            over_v = voc > inv.max_dc_v+1e-8
            volts = OperatingPoint() if over_v else operate(curves, inv.mppt_min_v, inv.mppt_max_v)
            limited = OperatingPoint() if over_v else operate(curves, inv.mppt_min_v, inv.mppt_max_v, l["max_current_a"])
            active_possible += limited.power
            curves_by_tracker[tracker] = curves
            summaries[tracker] = {"voc_v": voc, "isc_a": isc,
                "free": free, "voltage": volts, "limited": limited,
                "overvoltage": over_v, "isc_rating_exceeded": isc>l["max_isc_a"]+1e-8}
        candidates = [s for s in summaries.values()
                      if not s["overvoltage"] and s["limited"].power > 0]
        if not daylight or active_possible <= 1e-9:
            self.on = False
        elif self.on:
            self.on = active_possible >= inv.stop_power_w
        else:
            self.on = (active_possible >= inv.start_power_w and
                       any(s["voc_v"] >= inv.start_v for s in candidates))
        allocations = {}
        tracker_rows = {}
        for tracker, s in summaries.items():
            free, volts, limited = s["free"], s["voltage"], s["limited"]
            operating = limited if self.on else OperatingPoint()
            bypassed = 0
            for curve in curves_by_tracker[tracker]:
                amp = float(curve.amps(operating.voltage)) if operating.power > 0 else 0.
                a, b = curve.contributions(operating.voltage, amp)
                allocations.update(a)
                bypassed += b
            tracker_rows[tracker] = {
                "open_circuit_v": s["voc_v"], "unconstrained_mpp_v": free.voltage if free.power > 0 else math.nan,
                "operating_v": operating.voltage if operating.power > 0 else math.nan,
                "operating_a": operating.current, "available_dc_w": free.power,
                "dc_w": operating.power, "voltage_loss_w": max(0., free.power-volts.power),
                "current_loss_w": max(0., volts.power-limited.power),
                "startup_loss_w": max(0., limited.power-operating.power),
                "bypassed_groups": bypassed,
                "below_mppt_min": bool(free.power>0 and free.voltage < inv.mppt_min_v),
                "outside_rated_range": bool(operating.power>0 and not inv.rated_min_v <= operating.voltage <= inv.rated_max_v),
                "overvoltage": s["overvoltage"], "isc_rating_exceeded": s["isc_rating_exceeded"],
            }
        # The allocation is used as the DC total so module and aggregate energy
        # always agree; interpolation/rounding can only lower the reference.
        raw = float(sum(allocations.values()))
        wired = raw*(1-inv.dc_loss_pct/100.)
        after_aux = max(0., wired-inv.auxiliary_w)
        before_clip = after_aux*inv.efficiency(after_aux)
        limit = min(inv.nominal_ac_w, ac_limit_w) if ac_limit_w is not None else inv.nominal_ac_w
        ac = min(limit, before_clip)
        return allocations, ac, tracker_rows, {
            "mppt_voltage_loss_w": sum(s["voltage_loss_w"] for s in tracker_rows.values()),
            "mppt_current_loss_w": sum(s["current_loss_w"] for s in tracker_rows.values()),
            "startup_loss_w": sum(s["startup_loss_w"] for s in tracker_rows.values()),
            "inverter_conversion_loss_w": max(0., raw-before_clip),
            "ac_clipping_w": max(0., before_clip-ac),
            "inverter_on": self.on,
        }


def string_summary(layout):
    """STC string nameplate estimates; informational, not installation approval."""
    inv = layout.electrical.inverter
    rows = []
    for tracker in range(1, layout.mppt_count+1):
        strings = {}
        for m in layout.modules:
            if m.mppt == tracker:
                strings.setdefault(m.string, []).append(layout.electrical.module(m.id))
        for key, specs in strings.items():
            vmp = sum(s.vmp for s in specs)
            voc = sum(s.voc for s in specs)
            rows.append({"mppt": tracker, "string": key, "module_count": len(specs),
                         "vmp_stc_v": vmp, "voc_stc_v": voc,
                         "mppt_min_margin_v": vmp-inv.mppt_min_v,
                         "startup_margin_voc_v": voc-inv.start_v,
                         "rated_min_margin_v": vmp-inv.rated_min_v,
                         "max_dc_margin_voc_v": inv.max_dc_v-voc})
    return rows
