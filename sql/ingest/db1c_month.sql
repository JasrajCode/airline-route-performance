-- One DB1C month: about 20 million rows, one per surveyed passenger and direction of travel.
-- Fares are split between flights later, because the split depends only on the airports and carriers of a trip.
COPY (
    WITH tickets AS (
        SELECT
            make_date(SchFlYear, SchFlMonth, 1)                       AS flight_month,
            AirportGroup                                              AS airports,
            OpCarrierGroup                                            AS op_carriers,
            -- Marketing carrier. Regional airlines such as SkyWest fly for several brands, so competition is
            -- measured by the airline that sells the seat.
            MktCarrierGroup                                           AS mkt_carriers,
            -- A via point is a stop under the same flight number, so the airport pair is not a nonstop flight.
            regexp_replace(coalesce(SegmentViaGroup, ''), 'Null|:', '', 'g') <> '' AS has_via,
            Passengers                                                AS passengers,
            MktAmount                                                 AS gross,
            MktTax                                                    AS tax,
            MktAmount - MktTax                                        AS net,
            MilesTraveled                                             AS miles,
            PurchaseWindowGroup = '21AP'                              AS bought_late
        FROM read_parquet($source)
    )
    SELECT
        flight_month, airports, op_carriers, mkt_carriers, has_via,
        CASE
            WHEN contains(op_carriers, '--')                          THEN 'surface'
            WHEN net IS NULL OR miles IS NULL OR miles <= 0           THEN 'missing'
            WHEN net < 0                                              THEN 'negative'
            WHEN net < $min_paid_fare                                 THEN 'tax_only'
            WHEN net > $max_net_fare OR net / miles > $max_yield      THEN 'implausible'
            ELSE 'paid'
        END                                                           AS fare_status,
        sum(passengers)                                               AS passengers,
        sum(gross)                                                    AS gross,
        sum(tax)                                                      AS tax,
        sum(net)                                                      AS net,
        sum(net * net)                                                AS net_squared,
        sum(passengers) FILTER (bought_late)                          AS passengers_late_booking
    FROM tickets
    GROUP BY ALL
    ORDER BY airports, op_carriers, flight_month
) TO '{target}' (FORMAT parquet, COMPRESSION zstd);
