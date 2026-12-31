# Vendored from https://github.com/Greatdane/ha-toshiba-iolife
#   custom_components/toshiba_iolife/decoders/db.py  (MIT License, (c) 2026 contributors)
# Unmodified except this provenance header. See ../NOTICE for attribution.

"""Decode a Toshiba IoLIFE drum washer-dryer (0xDB) status body.

Tested on one machine (TW-127XP4L). The top-load washer (0xDA) uses the same layout, with a
longer course table and two extra fields (see DA_PROGRAM, rinse_once, sub_model).
Field map: https://github.com/Greatdane/toshiba-iolife-protocol (docs/washer-0xDB.md).
Only the fields listed in the guide as observed are confirmed; the rest follow the app's tables.
No Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .common import Command, bit, hour_minute, placeholder

MODE = {0: "none", 1: "wash_dry", 2: "wash", 3: "dry", 4: "clean_care", 5: "care"}
PROGRAM = {0: "none", 1: "standard", 2: "tub_clean", 3: "fast", 4: "careful", 5: "sixty_wash",
           6: "blanket", 7: "delicate", 8: "tub_clean_dry", 9: "memory", 10: "sterilization",
           11: "mute", 12: "soft", 13: "delicate_dryer"}
STATE = {0: "before_start", 1: "washing", 2: "washing", 3: "washing", 4: "rinsing", 5: "spinning",
         6: "spinning", 7: "finished", 10: "finished", 11: "finished", 12: "standby", 13: "standby",
         14: "accepting_settings", 16: "drying", 17: "drying", 18: "drying", 19: "finished",
         20: "soft_keep", 32: "mould_protect", 33: "tub_clean", 48: "finished", 100: "paused"}
STAGES = {0x02: "wash", 0x04: "rinse", 0x08: "spin", 0x10: "dry", 0x20: "soft_keep"}

# Courses shared by both washer types (newest app tables), beyond the tested PROGRAM list.
_COMMON_COURSES = {
    14: "soak", 15: "odor_eliminating", 16: "empty", 17: "degerm", 18: "auto_care",
    19: "auto_twice_wash", 20: "prewash_plus", 21: "uv_wash_and_dry", 22: "uv_dry_with_rotation",
    23: "uv_dry_without_rotation", 24: "forty_five_wash", 28: "fragrant_and_delicate",
    29: "tick_extermination", 30: "pollen", 33: "app_course_1", 34: "app_course_2",
    35: "app_course_3", 36: "app_course", 37: "uv_wash", 38: "uv_without_rotation",
    39: "uv_with_rotation", 40: "uv_deodorize_without_rotation", 41: "uv_deodorize_with_rotation",
    48: "sixty_tub_clean", 50: "tub_clean_wash_dry", 54: "tub_clean_2", 81: "sheets",
    82: "lace_curtain", 83: "towel", 84: "fleece", 85: "school_uniform", 86: "slacks_skirt",
    87: "jeans", 88: "cap", 89: "down_jacket", 90: "bet_putt", 91: "functional_underwear",
    92: "reusable_bag", 93: "duvet", 94: "t_shirt_recovery", 95: "sports_wear", 129: "light_dirt",
    130: "wash_thoroughly_and_rinse", 131: "quick_wash_and_dry", 132: "yellowing_off",
    133: "disinfection_clothing", 134: "keep_water_temperature", 135: "prewash",
    138: "fragrant_and_delicate_2", 145: "super_concentrated_soak", 146: "no_rinse_and_delicate",
    147: "t_shirt_recovery_pro", 160: "customize",
}
# Full course table of the top-load washer (0xDA, newest app table).
DA_PROGRAM = {**PROGRAM, **_COMMON_COURSES,
              49: "hot_wash", 51: "sanitization_dry", 53: "sanitization_deodorize",
              55: "tub_clean_tub_dry", 56: "tub_dry", 57: "sports_wear_2",
              60: "wrinkle_reduction", 61: "tub_wind_dry", 62: "indoor_dry", 64: "rinse_wait",
              137: "soak_2"}
DA_PROGRAM_OPTIONS = [*dict.fromkeys(DA_PROGRAM.values()), "other"]

# Last command echoed by the washer (b[1]); anything else means none.
COMMAND = {1: "temporary_stop", 2: "reservation_fix", 3: "reservation_cancel", 4: "reservation_start",
           5: "reservation_set", 6: "finish", 7: "auto_dispenser_setting_change"}
COMMAND_OPTIONS = ["none", *COMMAND.values()]
WASH_RINSE = {0: "none", 1: "wash", 2: "wash_to_rinse", 3: "rinse", 7: "hidden"}
WASH_RINSE_OPTIONS = [*WASH_RINSE.values(), "other"]
DEFAULT_DRY = {0: "energy_saving", 1: "speed", 2: "power_saving"}
DEFAULT_DRY_OPTIONS = [*DEFAULT_DRY.values(), "other"]
MACHINE_STATUS = {0: "power_off", 1: "power_on", 2: "running", 3: "pause", 4: "finish", 0x50: "pop_up"}
MACHINE_STATUS_OPTIONS = [*MACHINE_STATUS.values(), "other"]

# States in which a cycle is in progress.
ACTIVE_STATES = {"washing", "rinsing", "spinning", "drying", "mould_protect", "tub_clean", "paused"}

STATE_OPTIONS = ["off", *dict.fromkeys(STATE.values()), "other"]
MODE_OPTIONS = list(MODE.values())
PROGRAM_OPTIONS = [*PROGRAM.values(), "other"]


def wash_minutes(code: int) -> int | None:
    """Wash time setting: 0x81-0x8C mean 1-12 hours, other values are minutes; 0xFF is not set."""
    if code == 0xFF:
        return None
    return (code - 0x80) * 60 if 0x81 <= code <= 0x8C else code


@dataclass
class WasherStatus:
    state: str
    state_raw: int
    stage: str | None
    stages_pending: list[str]
    mode: str
    program: str
    remaining_s: int | None
    finish_hour: int | None
    finish_minute: int | None
    door_open: bool
    remaining_recalculating: bool
    drain_filter_clean: bool
    dryer_filter_clean: bool
    water_in_tub: bool
    over_capacity: bool
    error: int | None
    machine_status: int
    # Fields below are from the app's tables and not confirmed on hardware.
    program_raw: int = 0
    command: str = "none"
    clock: str | None = None
    wash_time_min: int | None = 0
    rinse_raw: int = 0
    spin_time_raw: int = 0
    dry_raw: int = 0
    wash_rinse: str = "none"
    ufb: bool = False
    temperature_raw: int = 0
    lock: bool = False
    tub_auto_clean: bool = False
    buzzer: bool = False
    rinse_mode: bool = False
    low_noise: bool = False
    energy_saving: bool = False
    hot_water_fifteen: bool = False
    rinse_once: bool = False  # 0xDA only
    dry_finish_adjust: int = 0
    spin_rotate_adjust: int = 0
    fungus_protect: bool = False
    drain_bubble_protect: bool = False
    default_dry: str = "energy_saving"
    moisturized_fine_finish: bool = False  # 0xDB only
    machine_status_name: str = "other"
    tub_hot: bool = False
    water_hot: bool = False
    drain_filter_care: bool = False
    app_course_number: int = 0
    sub_model: int = 0  # 0xDA only
    reservation_mode: int = 0
    op_wash_time: int = 0
    op_wash_rinses: int = 0
    op_wash_spin_time: int = 0
    op_wash_dry_time: int = 0
    op_wash_dry_rinses: int = 0
    op_wash_dry_spin_time: int = 0
    op_wash_dry_dry_set: int = 0
    op_dry_dry_set: int = 0
    detergent_level: int = 0
    detergent_level_note: int = 0
    detergent_auto: bool = False
    softener_level: int = 0
    softener_level_note: int = 0
    softener_auto: bool = False
    detergent_name: int = 0
    softener_name: int = 0
    detergent_amount: int = 0
    softener_amount: int = 0
    stages_at_start: list[str] = field(default_factory=list)
    reservation_earliest_hour: int | None = 0
    reservation_earliest_min_code: int = 0
    reservation_latest_hour: int | None = 0
    reservation_latest_min_code: int = 0
    body: bytes = field(repr=False, default=b"")

    @property
    def running(self) -> bool:
        return self.state in ACTIVE_STATES


def _clock(hour: int, minute: int, second: int) -> str | None:
    if hour > 23 or minute > 59 or second > 59:
        return None
    return f"{hour:02d}:{minute:02d}:{second:02d}"


# Longest plausible cycle; anything above is a placeholder. Seen on a real washer: EE EE EE EE on
# the first reading after pressing start, before the time has been calculated.
MAX_REMAINING_S = 24 * 3600


def _remaining(raw: bytes) -> int | None:
    value = int.from_bytes(raw, "little")
    return None if value > MAX_REMAINING_S else value


def _hour(value: int) -> int | None:
    return value if value <= 23 else None


def decode(body: bytes) -> WasherStatus:
    if len(body) < 47 or body[0] != 0x00:
        raise ValueError("not a 0xDB status body")
    b = body
    pending = [name for mask, name in STAGES.items() if b[18] & mask]
    finish_hour, finish_minute = hour_minute(b[5], b[4])
    state = STATE.get(b[19], "other")
    return WasherStatus(
        state=state,
        state_raw=b[19],
        stage=pending[0] if pending and state in ACTIVE_STATES | {"soft_keep"} else None,
        stages_pending=pending,
        mode=MODE.get(b[2], "none"),
        program=PROGRAM.get(b[3], "other"),
        remaining_s=_remaining(b[23:27]),
        finish_hour=finish_hour,
        finish_minute=finish_minute,
        door_open=bool(b[27] & 0x01),
        remaining_recalculating=bool(b[27] & 0x02),
        drain_filter_clean=bool(b[27] & 0x04),
        dryer_filter_clean=bool(b[28] & 0x02),
        water_in_tub=bool(b[27] & 0x20),
        over_capacity=bool(b[27] & 0x40),
        error=None if placeholder(b[20:22]) else b[20] | (b[21] << 8),
        machine_status=b[22],
        program_raw=b[3],
        command=COMMAND.get(b[1], "none"),
        clock=_clock(b[8], b[7], b[6]),
        wash_time_min=wash_minutes(b[9]),
        rinse_raw=b[10],
        spin_time_raw=b[11],
        dry_raw=b[12],
        wash_rinse=WASH_RINSE.get(b[13] & 0x07, "other"),
        ufb=bool(b[13] & 0x80),
        temperature_raw=b[14],
        lock=bool(b[15] & 0x01),
        tub_auto_clean=bool(b[15] & 0x02),
        buzzer=bool(b[15] & 0x04),
        rinse_mode=bool(b[15] & 0x08),
        low_noise=bool(b[15] & 0x10),
        energy_saving=bool(b[15] & 0x20),
        hot_water_fifteen=bool(b[15] & 0x40),
        rinse_once=bool(b[15] & 0x80),
        dry_finish_adjust=b[16] & 0x07,
        spin_rotate_adjust=(b[16] >> 3) & 0x03,
        fungus_protect=bool(b[16] & 0x20),
        drain_bubble_protect=bool(b[16] & 0x40),
        default_dry=DEFAULT_DRY.get(b[17] & 0x03, "other"),
        moisturized_fine_finish=bool(b[17] & 0x40),
        machine_status_name=MACHINE_STATUS.get(b[22], "other"),
        tub_hot=bool(b[27] & 0x08),
        water_hot=bool(b[27] & 0x10),
        drain_filter_care=bool(b[28] & 0x01),
        app_course_number=(b[28] >> 2) & 0x0F,
        sub_model=(b[28] >> 6) & 0x03,
        reservation_mode=b[29],
        op_wash_time=b[30],
        op_wash_rinses=b[31],
        op_wash_spin_time=b[32],
        op_wash_dry_time=b[33],
        op_wash_dry_rinses=b[34],
        op_wash_dry_spin_time=b[35],
        op_wash_dry_dry_set=b[36],
        op_dry_dry_set=b[37],
        detergent_level=b[38] & 0x0F,
        detergent_level_note=(b[38] >> 4) & 0x07,
        detergent_auto=bool(b[38] & 0x80),
        softener_level=b[39] & 0x0F,
        softener_level_note=(b[39] >> 4) & 0x07,
        softener_auto=bool(b[39] & 0x80),
        detergent_name=b[40],
        softener_name=b[41],
        detergent_amount=b[42],
        softener_amount=b[43],
        stages_at_start=[name for mask, name in STAGES.items() if b[44] & mask],
        reservation_earliest_hour=_hour((b[45] >> 3) & 0x1F),
        reservation_earliest_min_code=b[45] & 0x07,
        reservation_latest_hour=_hour((b[46] >> 3) & 0x1F),
        reservation_latest_min_code=b[46] & 0x07,
        body=bytes(body),
    )


# --- Control (opt-in, untested) ---------------------------------------------------------------
# Built from the app's washer decoders (newest 0xDB and 0xDA tables): the app merges the current
# status with the requested change into a 47-byte body: byte 0 = 0x00, byte 1 = command, bytes
# 2-17 = settings, bytes 38-43 = auto-dosing settings, everything else 0xFF.

CONTROL_LEN = 47
COMMAND_CODES = {name: code for code, name in COMMAND.items()}
MODE_CODES = {name: code for code, name in MODE.items() if code}
# The only mode known not to heat. Starting a cycle in any other mode is a heating command: wash
# and dry and dry do dry, and the care modes can run courses that dry (tub clean with drying).
WASH_ONLY_MODE = MODE_CODES["wash"]
# Commands that start a cycle now, schedule it or confirm a scheduled one.
START_COMMANDS = (COMMAND_CODES["reservation_fix"], COMMAND_CODES["reservation_start"],
                  COMMAND_CODES["reservation_set"])

# Setting flags the app writes back: name -> (byte, mask).
SETTING_FLAGS: dict[str, tuple[int, int]] = {
    "ufb": (13, 0x80), "child_lock": (15, 0x01), "tub_auto_clean": (15, 0x02), "buzzer": (15, 0x04),
    "rinse_mode": (15, 0x08), "low_noise": (15, 0x10), "energy_saving": (15, 0x20),
    "hot_water_fifteen": (15, 0x40), "fungus_protect": (16, 0x20), "drain_bubble_protect": (16, 0x40),
    "detergent_auto": (38, 0x80), "softener_auto": (39, 0x80),
}
DB_SETTING_FLAGS = {**SETTING_FLAGS, "moisturized_fine_finish": (17, 0x40)}
DA_SETTING_FLAGS = {**SETTING_FLAGS, "rinse_once": (15, 0x80)}
# Changing auto dosing uses its own command code; every other setting goes with "none".
_DISPENSER = ("detergent_auto", "softener_auto")
DEFAULT_DRY_CODES = {name: code for code, name in DEFAULT_DRY.items()}


def _control_base(status: WasherStatus, top_load: bool) -> bytearray:
    s = status.body
    b = bytearray([0xFF] * CONTROL_LEN)
    b[0], b[1] = 0x00, 0x00
    b[2:15] = s[2:15]
    # The app rebuilds bytes 15-17 from the setting bits only (0xDA also has the single-rinse bit
    # in byte 15; 0xDB has the moisturised-finish bit in byte 17).
    b[15] = s[15] & (0xFF if top_load else 0x7F)
    b[16] = s[16] & 0x7F
    b[17] = s[17] & (0x03 if top_load else 0x43)
    b[38] = s[38] & 0xF0
    b[39] = s[39] & 0xF0
    b[40:44] = s[40:44]
    return b


def _cmd(device_type: int, body: bytearray, description: str) -> Command:
    may_dry = body[1] in START_COMMANDS and body[2] != WASH_ONLY_MODE
    return Command(device_type, bytes(body), description, heating=may_dry)


def command(status: WasherStatus, name: str, device_type: int = 0xDB) -> Command:
    """A cycle command (temporary_stop, reservation_start, reservation_cancel, finish, ...)."""
    b = _control_base(status, device_type == 0xDA)
    b[1] = COMMAND_CODES[name]
    return _cmd(device_type, b, f"command {name}")


def set_timer(status: WasherStatus, hour: int, minute: int, device_type: int = 0xDB) -> Command:
    """Set the end time of a timed (reserved) cycle: command reservation_set, bytes 4-5."""
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("invalid time")
    b = _control_base(status, device_type == 0xDA)
    b[1], b[4], b[5] = COMMAND_CODES["reservation_set"], minute, hour
    return _cmd(device_type, b, f"set timer end {hour:02d}:{minute:02d}")


def set_flag(status: WasherStatus, name: str, on: bool, device_type: int = 0xDB) -> Command:
    flags = DA_SETTING_FLAGS if device_type == 0xDA else DB_SETTING_FLAGS
    i, mask = flags[name]
    b = _control_base(status, device_type == 0xDA)
    b[i] = bit(b[i], mask, on)
    if name in _DISPENSER:
        b[1] = COMMAND_CODES["auto_dispenser_setting_change"]
    return _cmd(device_type, b, f"set {name} {'on' if on else 'off'}")


def set_mode(status: WasherStatus, mode: str, device_type: int = 0xDB) -> Command:
    b = _control_base(status, device_type == 0xDA)
    b[2] = MODE_CODES[mode]
    return _cmd(device_type, b, f"set mode {mode}")


def set_course(status: WasherStatus, course: str, device_type: int = 0xDB) -> Command:
    table = DA_PROGRAM if device_type == 0xDA else PROGRAM
    code = next(c for c, n in table.items() if n == course and c)
    b = _control_base(status, device_type == 0xDA)
    b[3] = code
    return _cmd(device_type, b, f"set course {course}")


def set_default_dry(status: WasherStatus, value: str, device_type: int = 0xDB) -> Command:
    b = _control_base(status, device_type == 0xDA)
    b[17] = (b[17] & ~0x03 & 0xFF) | DEFAULT_DRY_CODES[value]
    return _cmd(device_type, b, f"set default drying {value}")


def set_adjust(status: WasherStatus, name: str, value: int, device_type: int = 0xDB) -> Command:
    """dry_finish_adjust (byte 16 bits 0-2, 0-7) or spin_rotate_adjust (bits 3-4, 0-3)."""
    shift, mask = {"dry_finish_adjust": (0, 0x07), "spin_rotate_adjust": (3, 0x03)}[name]
    if not 0 <= value <= mask:
        raise ValueError("out of range")
    b = _control_base(status, device_type == 0xDA)
    b[16] = (b[16] & ~(mask << shift) & 0xFF) | (value << shift)
    return _cmd(device_type, b, f"set {name} {value}")
