# -*- coding: utf-8 -*-
__title__ = "Weld"
__doc__ = ("Select one or more fabrication pipes first. Changes each pipe's free end "
           "to Weld Ends: Bevel End 37.5. Pipes with both ends free or both "
           "ends connected are skipped and left selected.")

__persistentengine__ = True     # pyRevit: keep the engine for the toast and the "Check These" window

import ci_endconn

# Exact connector name as shown in the Edit Part > Connectors dropdown. The logic is in lib/ci_endconn.py.
ci_endconn.run(__title__, "Weld Ends: Bevel End 37.5", "Change Connector to Weld End")
