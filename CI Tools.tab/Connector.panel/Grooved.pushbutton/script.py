# -*- coding: utf-8 -*-
__title__ = "Grooved"
__doc__ = ("Select one or more fabrication pipes first. Changes each pipe's free end "
           "to Grooved Ends: Grooved End. Pipes with both ends free or both "
           "ends connected are skipped and left selected.")

__persistentengine__ = True     # pyRevit: keep the engine for the toast and the "Check These" window

import ci_endconn

# Exact connector name as shown in the Edit Part > Connectors dropdown. The logic is in lib/ci_endconn.py.
ci_endconn.run(__title__, "Grooved Ends: Grooved End", "Change Connector to Grooved End")
