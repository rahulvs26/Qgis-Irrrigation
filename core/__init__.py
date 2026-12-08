# -*- coding: utf-8 -*-
"""Pure-Python EPANET 2.0 engine for the Hydraulic Modeler plugin.

Public entry points mirror the EPANET Toolkit so that existing EPANET
automation code can be pointed at this package instead of epanet2.dll.
"""

from .constants import *          # noqa: F401,F403
from .model import (Network, Node, Link, Pattern, Curve, Control,
                    Options, Times, EpanetError)                 # noqa: F401
from .units import Units                                          # noqa: F401
from .inp import read_inp, write_inp, InpReader, InpWriter        # noqa: F401
from .solver import HydraulicSolver                               # noqa: F401
from .toolkit import EpanetToolkit                                # noqa: F401
from .validate import (validate_network, validate_results,          # noqa: F401
                       Issue)
from .sectors import classify_sectors, sector_summary, Sector      # noqa: F401

__all__ = [
    "Network", "Node", "Link", "Pattern", "Curve", "Control",
    "Options", "Times", "EpanetError", "Units",
    "read_inp", "write_inp", "InpReader", "InpWriter",
    "HydraulicSolver", "EpanetToolkit",
    "validate_network", "validate_results", "Issue",
    "classify_sectors", "sector_summary", "Sector",
]
