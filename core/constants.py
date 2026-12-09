# -*- coding: utf-8 -*-
"""EPANET 2.0 Toolkit constants, mirrored from the public EPANET 2.0 headers.

These integer codes are identical to those exported by epanet2.dll so that the
pure-Python engine can present the same API surface to callers.
"""

# --- node types -----------------------------------------------------------
EN_JUNCTION = 0
EN_RESERVOIR = 1
EN_TANK = 2

# --- link types -----------------------------------------------------------
EN_CVPIPE = 0
EN_PIPE = 1
EN_PUMP = 2
EN_PRV = 3
EN_PSV = 4
EN_PBV = 5
EN_FCV = 6
EN_TCV = 7
EN_GPV = 8

NODE_TYPE_NAMES = {
    EN_JUNCTION: "Junction",
    EN_RESERVOIR: "Reservoir",
    EN_TANK: "Tank",
}

LINK_TYPE_NAMES = {
    EN_CVPIPE: "CV",
    EN_PIPE: "Pipe",
    EN_PUMP: "Pump",
    EN_PRV: "PRV",
    EN_PSV: "PSV",
    EN_PBV: "PBV",
    EN_FCV: "FCV",
    EN_TCV: "TCV",
    EN_GPV: "GPV",
}

# --- node properties ------------------------------------------------------
EN_ELEVATION = 0
EN_BASEDEMAND = 1
EN_PATTERN = 2
EN_EMITTER = 3
EN_INITQUAL = 4
EN_SOURCEQUAL = 5
EN_SOURCEPAT = 6
EN_SOURCETYPE = 7
EN_TANKLEVEL = 8
EN_DEMAND = 9
EN_HEAD = 10
EN_PRESSURE = 11
EN_QUALITY = 12
EN_SOURCEMASS = 13
EN_INITVOLUME = 14
EN_MIXMODEL = 15
EN_MIXZONEVOL = 16
EN_TANKDIAM = 17
EN_MINVOLUME = 18
EN_VOLCURVE = 19
EN_MINLEVEL = 20
EN_MAXLEVEL = 21
EN_MIXFRACTION = 22
EN_TANK_KBULK = 23

# --- link properties ------------------------------------------------------
EN_DIAMETER = 0
EN_LENGTH = 1
EN_ROUGHNESS = 2
EN_MINORLOSS = 3
EN_INITSTATUS = 4
EN_INITSETTING = 5
EN_KBULK = 6
EN_KWALL = 7
EN_FLOW = 8
EN_VELOCITY = 9
EN_HEADLOSS = 10
EN_STATUS = 11
EN_SETTING = 12
EN_ENERGY = 13

# --- time parameters ------------------------------------------------------
EN_DURATION = 0
EN_HYDSTEP = 1
EN_QUALSTEP = 2
EN_PATTERNSTEP = 3
EN_PATTERNSTART = 4
EN_REPORTSTEP = 5
EN_REPORTSTART = 6
EN_RULESTEP = 7
EN_STATISTIC = 8
EN_PERIODS = 9
EN_STARTTIME = 10

# --- object counts --------------------------------------------------------
EN_NODECOUNT = 0
EN_TANKCOUNT = 1
EN_LINKCOUNT = 2
EN_PATCOUNT = 3
EN_CONTROLCOUNT = 4
# Not part of the EPANET 2.0 API; present so callers can count curves.
EN_CURVECOUNT = 5

# --- analysis options -----------------------------------------------------
EN_TRIALS = 0
EN_ACCURACY = 1
EN_TOLERANCE = 2
EN_EMITEXPON = 3
EN_DEMANDMULT = 4
# EPANET 2.1 extensions, kept at their published codes so that modern
# Toolkit code still resolves them here.
EN_HEADERROR = 5
EN_FLOWCHANGE = 6
EN_HEADLOSSFORM = 7
EN_GLOBALEFFIC = 8
EN_GLOBALPRICE = 9

# --- quality options ------------------------------------------------------
EN_NONE = 0
EN_CHEM = 1
EN_AGE = 2
EN_TRACE = 3

# --- headloss formulas ----------------------------------------------------
EN_HW = 0   # Hazen-Williams
EN_DW = 1   # Darcy-Weisbach
EN_CM = 2   # Chezy-Manning

HEADLOSS_FORMULAS = {EN_HW: "H-W", EN_DW: "D-W", EN_CM: "C-M"}

# --- flow units -----------------------------------------------------------
EN_CFS = 0
EN_GPM = 1
EN_MGD = 2
EN_IMGD = 3
EN_AFD = 4
EN_LPS = 5
EN_LPM = 6
EN_MLD = 7
EN_CMH = 8
EN_CMD = 9

FLOW_UNIT_NAMES = {
    EN_CFS: "CFS",
    EN_GPM: "GPM",
    EN_MGD: "MGD",
    EN_IMGD: "IMGD",
    EN_AFD: "AFD",
    EN_LPS: "LPS",
    EN_LPM: "LPM",
    EN_MLD: "MLD",
    EN_CMH: "CMH",
    EN_CMD: "CMD",
}

FLOW_UNIT_BY_NAME = {v: k for k, v in FLOW_UNIT_NAMES.items()}

# --- status codes (EN_STATUS / link status) -------------------------------
EN_CLOSED = 0
EN_OPEN = 1
EN_ACTIVE = 2

# --- control types --------------------------------------------------------
EN_LOWLEVEL = 0
EN_HILEVEL = 1
EN_TIMER = 2
EN_TIMEOFDAY = 3

# --- statistic options ----------------------------------------------------
EN_SERIES = 0
EN_AVERAGE = 1
EN_MINIMUM = 2
EN_MAXIMUM = 3
EN_RANGE = 4

# --- pump curve types (EPANET 2.0) ---------------------------------------
EN_CONST_HP = 0
EN_POWER_FUNC = 1
EN_CUSTOM = 2
EN_NOCURVE = 3

# --- valve headloss types -------------------------------------------------
EN_TCV_LOSS = 0

# --- mixing models --------------------------------------------------------
EN_MIX1 = 0   # complete mixing
EN_MIX2 = 1   # two-compartment
EN_MIX3 = 2   # FIFO plug flow
EN_LIFO = 3   # LIFO plug flow

# --- quality source types -------------------------------------------------
EN_CONCEN = 0
EN_MASS = 1
EN_SETPOINT = 2
EN_FLOWPACED = 3

# --- simulation constants -------------------------------------------------
BIG = 1.0e10
TINY = 1.0e-6
MISSING = -1.0e10

# Unit-system pressure conversion: EPANET reports pressure in psi (US) / m (SI)
PSI_PER_FOOT = 0.4333
FOOT_PER_PSI = 1.0 / PSI_PER_FOOT

# Number of seconds per day (EPANET time base)
SEC_PER_DAY = 86400


def node_param_name(code):
    """Return the canonical text name for an EN_* node parameter code."""
    return _node_param_names().get(code)


def link_param_name(code):
    """Return the canonical text name for an EN_* link parameter code."""
    return _link_param_names().get(code)


def _node_param_names():
    global _NODE_PARAM_NAMES
    try:
        return _NODE_PARAM_NAMES
    except NameError:
        pass
    _NODE_PARAM_NAMES = {
        EN_ELEVATION: "Elevation", EN_BASEDEMAND: "Base Demand",
        EN_PATTERN: "Pattern", EN_EMITTER: "Emitter Coeff.",
        EN_INITQUAL: "Initial Quality", EN_SOURCEQUAL: "Source Quality",
        EN_SOURCEPAT: "Source Pattern", EN_SOURCETYPE: "Source Type",
        EN_TANKLEVEL: "Initial Tank Level", EN_DEMAND: "Demand",
        EN_HEAD: "Head", EN_PRESSURE: "Pressure", EN_QUALITY: "Quality",
        EN_SOURCEMASS: "Source Mass", EN_INITVOLUME: "Init. Volume",
        EN_MIXMODEL: "Mixing Model", EN_MIXZONEVOL: "Mixing Zone Vol.",
        EN_TANKDIAM: "Tank Diameter", EN_MINVOLUME: "Min. Volume",
        EN_VOLCURVE: "Volume Curve", EN_MINLEVEL: "Min. Level",
        EN_MAXLEVEL: "Max. Level", EN_MIXFRACTION: "Mix Fraction",
        EN_TANK_KBULK: "Bulk Coeff.",
    }
    return _NODE_PARAM_NAMES


def _link_param_names():
    global _LINK_PARAM_NAMES
    try:
        return _LINK_PARAM_NAMES
    except NameError:
        pass
    _LINK_PARAM_NAMES = {
        EN_DIAMETER: "Diameter", EN_LENGTH: "Length",
        EN_ROUGHNESS: "Roughness", EN_MINORLOSS: "Minor Loss",
        EN_INITSTATUS: "Init. Status", EN_INITSETTING: "Init. Setting",
        EN_KBULK: "Bulk Coeff.", EN_KWALL: "Wall Coeff.",
        EN_FLOW: "Flow", EN_VELOCITY: "Velocity",
        EN_HEADLOSS: "Headloss", EN_STATUS: "Status",
        EN_SETTING: "Setting", EN_ENERGY: "Energy",
    }
    return _LINK_PARAM_NAMES
