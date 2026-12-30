-- One month of BTS on-time data (about 600,000 flights), aggregated by airline, airport pair and month.
-- Sums and counts are stored so that later groupings give correct rates.
COPY (
    SELECT
        date_trunc('month', FlightDate)::DATE                         AS month,
        Reporting_Airline                                             AS carrier,
        Origin                                                        AS origin,
        Dest                                                          AS dest,
        count(*)                                                      AS flights,
        sum(Cancelled)::INT                                           AS cancelled,
        sum(Diverted)::INT                                            AS diverted,
        count(*) FILTER (Cancelled = 1 AND CancellationCode = 'A')    AS cancelled_carrier,
        count(*) FILTER (Cancelled = 1 AND CancellationCode = 'B')    AS cancelled_weather,
        count(*) FILTER (Cancelled = 1 AND CancellationCode = 'C')    AS cancelled_airspace,
        count(ArrDelay)                                               AS arrivals,
        sum(ArrDel15)::INT                                            AS arrived_late,
        sum(ArrDelayMinutes)                                          AS late_minutes,
        count(*) FILTER (ArrDelayMinutes >= 60)                       AS late_60,
        sum(CarrierDelay)                                             AS minutes_carrier,
        sum(WeatherDelay)                                             AS minutes_weather,
        sum(NASDelay)                                                 AS minutes_airspace,
        sum(SecurityDelay)                                            AS minutes_security,
        sum(LateAircraftDelay)                                        AS minutes_late_aircraft,
        sum(CRSElapsedTime) FILTER (ArrDelay IS NOT NULL)             AS scheduled_minutes,
        sum(ActualElapsedTime)                                        AS actual_minutes
    FROM read_csv($source, header = true, sample_size = 20000, types = {
        'FlightDate': 'DATE', 'Reporting_Airline': 'VARCHAR', 'Origin': 'VARCHAR', 'Dest': 'VARCHAR',
        'CancellationCode': 'VARCHAR', 'Tail_Number': 'VARCHAR', 'Cancelled': 'DOUBLE',
        'Diverted': 'DOUBLE', 'ArrDelay': 'DOUBLE', 'ArrDelayMinutes': 'DOUBLE', 'ArrDel15': 'DOUBLE',
        'CarrierDelay': 'DOUBLE', 'WeatherDelay': 'DOUBLE', 'NASDelay': 'DOUBLE',
        'SecurityDelay': 'DOUBLE', 'LateAircraftDelay': 'DOUBLE', 'CRSElapsedTime': 'DOUBLE',
        'ActualElapsedTime': 'DOUBLE'
    }, ignore_errors = false, null_padding = true, all_varchar = false)
    GROUP BY ALL
    ORDER BY carrier, origin, dest
) TO '{target}' (FORMAT parquet, COMPRESSION zstd);
