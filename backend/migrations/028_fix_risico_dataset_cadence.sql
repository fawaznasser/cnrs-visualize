-- Dataset cadence describes the native timeline exposed by the API. Daily
-- summary variables may share the RISICOLEBANON dataset, but must not change
-- its tri-hourly model cadence.
UPDATE datasets
SET time_step_seconds = 10800,
    updated_at = now()
WHERE name IN (
    'RISICOLEBANON',
    'RISICO Local Dead Fine Fuel Moisture',
    'RISICO Local Meteorological Fire Danger',
    'RISICO Local Potential Fireline Intensity',
    'RISICO Local PPF-Adjusted Rate of Spread',
    'RISICOLEBANON Local PPF Reconstruction',
    'RISICO Local Wind-Topography Effect',
    'RISICOLEBANON Local Mohafaza P75-V Reconstruction'
);

UPDATE datasets
SET time_step_seconds = 86400,
    updated_at = now()
WHERE name IN (
    'RISICO LIBANO AGGR',
    'RISICOLEBANON_AGGR',
    'RISICO Lebanon Daily Persistent DFMC',
    'RISICO Lebanon Daily Persistent FLI',
    'RISICO Lebanon Daily Persistent ROS',
    'RISICO Lebanon Daily Persistent Wind-Topography Effect'
);
