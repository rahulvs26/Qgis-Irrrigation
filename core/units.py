# -*- coding: utf-8 -*-
"""Unit conversion factors.

Every value is stored internally in EPANET's native units:
feet, cubic feet per second, seconds. Display values are obtained by
multiplying by the corresponding factor (``display = internal * ucf``).
"""

from . import constants as C

# Flow units per cubic foot per second.
FLOW_FACTORS = {
    C.EN_CFS: 1.0,
    C.EN_GPM: 448.831,
    C.EN_MGD: 0.64632,
    C.EN_IMGD: 0.5382,
    C.EN_AFD: 1.9837,
    C.EN_LPS: 28.317,
    C.EN_LPM: 1699.0,
    C.EN_MLD: 2.4466,
    C.EN_CMH: 101.94,
    C.EN_CMD: 2446.6,
}

# Flow units that imply the SI (metric) unit system.
SI_FLOW_UNITS = {
    C.EN_LPS, C.EN_LPM, C.EN_MLD, C.EN_CMH, C.EN_CMD,
}

FT_TO_M = 0.3048
FT3_TO_M3 = 0.028316846592
PSI_PER_FT = 0.4333


class Units(object):
    """Conversion factors between internal and display units."""

    def __init__(self, flow_units=C.EN_GPM):
        self.flow_units = flow_units
        self.si = flow_units in SI_FLOW_UNITS
        self.flow = FLOW_FACTORS[flow_units]
        if self.si:
            self.length = FT_TO_M
            self.elev = FT_TO_M
            self.head = FT_TO_M
            self.diam = 304.8          # mm per foot
            self.pressure = FT_TO_M    # metres of head
            self.volume = FT3_TO_M3
            self.velocity = FT_TO_M
            self.headloss = FT_TO_M
        else:
            self.length = 1.0
            self.elev = 1.0
            self.head = 1.0
            self.diam = 12.0           # inches per foot
            self.pressure = PSI_PER_FT
            self.volume = 1.0
            self.velocity = 1.0
            self.headloss = 1.0

    # -- internal -> display ------------------------------------------------
    def to_display_flow(self, v):
        return v * self.flow

    def to_display_head(self, v):
        return v * self.head

    def to_display_pressure(self, v):
        return v * self.pressure

    def to_display_diameter(self, v):
        return v * self.diam

    def to_display_length(self, v):
        return v * self.length

    def to_display_velocity(self, v):
        return v * self.velocity

    def to_display_volume(self, v):
        return v * self.volume

    def to_display_headloss(self, v):
        return v * self.headloss

    # -- display -> internal ------------------------------------------------
    def from_display_flow(self, v):
        return v / self.flow

    def from_display_head(self, v):
        return v / self.head

    def from_display_pressure(self, v):
        return v / self.pressure

    def from_display_diameter(self, v):
        return v / self.diam

    def from_display_length(self, v):
        return v / self.length

    def from_display_volume(self, v):
        return v / self.volume

    @property
    def flow_unit_name(self):
        return C.FLOW_UNIT_NAMES[self.flow_units]

    @property
    def pressure_unit_name(self):
        return "m" if self.si else "psi"

    @property
    def length_unit_name(self):
        return "m" if self.si else "ft"

    @property
    def diam_unit_name(self):
        return "mm" if self.si else "in"

    def __repr__(self):
        return "<Units %s>" % self.flow_unit_name


def link_setting_to_display(link, units):
    """A link's setting in the units a layer or INP file shows it in.

    Valve pressure settings (PRV/PSV/PBV) are shown as pressure - psi for
    US flow units, metres of head for SI - and FCV settings as a flow.
    Pump speed and every other setting are dimensionless.
    """
    if link.is_valve:
        if link.type in (C.EN_PRV, C.EN_PSV, C.EN_PBV):
            return link.setting * units.pressure
        if link.type == C.EN_FCV:
            return link.setting * units.flow
    return link.setting


def link_setting_from_display(link, value, units):
    """Convert a layer or INP setting into the engine's internal units."""
    if link.is_valve:
        if link.type in (C.EN_PRV, C.EN_PSV, C.EN_PBV):
            return value / units.pressure if units.pressure else value
        if link.type == C.EN_FCV:
            return value / units.flow if units.flow else value
    return value
