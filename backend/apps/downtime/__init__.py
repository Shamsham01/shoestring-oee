"""Reserved app label. Manual downtime is the pause projection in ``apps.jobs``.

Do not add an interval table or an event type here. A future sensor or MQTT
message must become, or be matched to, the same pause. A second interval
would count the stop twice.
"""
