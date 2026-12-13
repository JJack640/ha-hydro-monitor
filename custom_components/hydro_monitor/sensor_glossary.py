"""Plain-language explanations for Hydro Monitor's official NIWIS sensors.

Many of Hydro Monitor's sensors mirror NIWIS's own hydrological abbreviations
(MQ, MNQ, NQ, GlW, ...), which are standard terminology for hydrologists but
not self-explanatory to a general Home Assistant user. Home Assistant has no
built-in mechanism for a per-entity "description" tooltip on the device
page, so this text is instead surfaced as a "description" extra_state_attribute,
visible in each entity's "more info" dialog. Like device model text (see
.localization), this has no translation_key mechanism and must be resolved
manually against the configured instance language.
"""

from __future__ import annotations

from typing import Final

SENSOR_GLOSSARY: Final = {
    "percentile_rank": {
        "en": (
            "Where the current value stands in this station's own history of "
            "daily values (up to 30 years): the share of days that were lower. "
            "8 means lower than 92 % of the days, that is low water; 99 means "
            "higher than 99 % of them. Calculated by Hydro Monitor from the "
            "validated daily values (instantaneous daily maxima, so a flood "
            "reads slightly lower than against daily means); not an official "
            "figure. Hydrologists' Q95 is the opposite reading (the flow "
            "exceeded 95 % of the time). Unavailable until the history is "
            "downloaded (a few seconds after setup) and for stations with "
            "less than three years of validated values; the attributes say "
            "why. Not a flood warning: see vigicrues.gouv.fr."
        ),
        "de": (
            "Wo der aktuelle Wert in der eigenen Historie dieser Station "
            "liegt (Tageswerte, bis zu 30 Jahre): der Anteil der Tage, die "
            "niedriger waren. 8 bedeutet niedriger als 92 % der Tage, also "
            "Niedrigwasser; 99 bedeutet höher als 99 % davon. Von Hydro "
            "Monitor aus den validierten Tageswerten berechnet (momentane "
            "Tagesmaxima, ein Hochwasser liegt daher etwas niedriger als "
            "gegenüber Tagesmitteln); keine amtliche Größe. Das Q95 der "
            "Hydrologie ist die umgekehrte Lesart (der Abfluss, der an 95 % "
            "der Zeit überschritten wird). Nicht verfügbar, bis die Historie "
            "geladen ist (wenige Sekunden nach dem Einrichten), und bei "
            "Stationen mit weniger als drei Jahren validierter Werte; die "
            "Attribute nennen den Grund. Keine Hochwasserwarnung: siehe "
            "vigicrues.gouv.fr."
        ),
        "fr": (
            "Position de la valeur actuelle dans l'historique propre à cette "
            "station (valeurs journalières, jusqu'à 30 ans) : la part des jours "
            "où la valeur était plus basse. 8 signifie plus bas que 92 % des "
            "jours, donc des basses eaux ; 99 signifie plus haut que 99 % "
            "d'entre eux. Calculé par Hydro Monitor à partir des valeurs "
            "journalières validées (maxima instantanés journaliers : une crue "
            "ressort donc un peu plus bas que par rapport à des moyennes "
            "journalières) ; ce n'est pas une grandeur officielle. Le Q95 des "
            "hydrologues se lit à l'inverse (le débit dépassé 95 % du temps). "
            "Indisponible tant que l'historique n'est pas chargé (quelques "
            "secondes après la configuration) et pour les stations qui ont "
            "moins de trois ans de valeurs validées ; les attributs en donnent "
            "la raison. Ce n'est pas une alerte de crue : voir "
            "vigicrues.gouv.fr."
        ),
    },
    "history_class": {
        "en": (
            "The part of the station's own history the current value falls "
            "in, from its percentile: very low (below the 5th percentile), "
            "low (to the 25th), normal (to the 75th), elevated (to the 90th), "
            "high (to the 99th), very high (to the 99.9th) and extreme. The "
            "classes are a convention of this project, not official indices "
            "(for low water the regulations use the QMNA5 and the VCNx, for "
            "floods return periods). See the percentile sensor for the basis."
        ),
        "de": (
            "Der Teil der eigenen Historie der Station, in den der aktuelle "
            "Wert fällt, nach seinem Perzentil: sehr niedrig (unter dem 5. "
            "Perzentil), niedrig (bis zum 25.), normal (bis zum 75.), erhöht "
            "(bis zum 90.), hoch (bis zum 99.), sehr hoch (bis zum 99,9.) und "
            "extrem. Die Klassen sind eine Konvention dieses Projekts, keine "
            "amtlichen Kennzahlen (für Niedrigwasser gelten QMNA5 und VCNx, "
            "für Hochwasser Wiederkehrintervalle). Grundlage: siehe den "
            "Perzentil-Sensor."
        ),
        "fr": (
            "La partie de l'historique propre à la station dans laquelle se "
            "situe la valeur actuelle, d'après son percentile : très bas (sous "
            "le 5ᵉ percentile), bas (jusqu'au 25ᵉ), normal (jusqu'au 75ᵉ), "
            "assez haut (jusqu'au 90ᵉ), haut (jusqu'au 99ᵉ), très haut "
            "(jusqu'au 99,9ᵉ) et extrême. Ces classes sont une convention de ce "
            "projet et non des indices officiels (pour les basses eaux, la "
            "réglementation s'appuie sur le QMNA5 et les VCNx, pour les crues "
            "sur des périodes de retour). Voir le capteur de percentile pour la "
            "base de calcul."
        ),
    },
    "level_state": {
        "en": (
            "PEGELONLINE's own classification of the current water level "
            "against the gauge's mean low water (MNW) and mean high water "
            "(MHW): low (at or below MNW), normal, or high (at or above "
            "MHW). Unavailable when the gauge has no such reference values "
            "or reports a fault."
        ),
        "de": (
            "PEGELONLINEs eigene Einordnung des aktuellen Wasserstands "
            "gegenüber dem mittleren Niedrigwasser (MNW) und dem mittleren "
            "Hochwasser (MHW) des Pegels: niedrig (auf oder unter MNW), "
            "normal oder hoch (auf oder über MHW). Nicht verfügbar, wenn "
            "der Pegel keine solchen Bezugswerte hat oder eine Störung "
            "meldet."
        ),
        "fr": (
            "Classement propre à PEGELONLINE de la hauteur d'eau actuelle par "
            "rapport aux basses eaux moyennes (MNW) et aux hautes eaux moyennes "
            "(MHW) de la station : basse (à ou sous le MNW), normale ou haute "
            "(à ou au-dessus du MHW). Indisponible lorsque la station n'a pas "
            "de telles valeurs de référence ou signale un défaut."
        ),
    },
    "low_water_class": {
        "en": (
            "NIWIS's official current low-water classification (extremely "
            "low / very low / low / no low water), based on today's value "
            "compared to the classification boundaries."
        ),
        "de": (
            "NIWIS' offizielle aktuelle Niedrigwasserklassifikation (extrem "
            "niedrig / sehr niedrig / niedrig / kein Niedrigwasser), "
            "basierend auf dem heutigen Wert im Vergleich zu den "
            "Klassifikationsgrenzen."
        ),
        "fr": (
            "Classification officielle actuelle de NIWIS pour les basses eaux "
            "(extrêmement bas / très bas / bas / pas d'étiage), d'après la "
            "valeur du jour comparée aux seuils de classification."
        ),
    },
    "official_development_7d": {
        "en": "NIWIS's own assessment of how the value has developed over the last 7 days.",
        "de": "NIWIS' eigene Einschätzung, wie sich der Wert in den letzten 7 Tagen entwickelt hat.",
        "fr": (
            "L'évaluation propre à NIWIS de l'évolution de la valeur au cours "
            "des 7 derniers jours."
        ),
    },
    "boundary_static_extremely_low": {
        "en": (
            "Fixed threshold below which NIWIS classifies the value as "
            "\"extremely low\", unchanged throughout the year."
        ),
        "de": (
            "Fester Schwellenwert, unterhalb dessen NIWIS den Wert als "
            "„extrem niedrig“ einstuft, das ganze Jahr über unverändert."
        ),
        "fr": (
            "Seuil fixe en dessous duquel NIWIS classe la valeur comme « "
            "extrêmement basse », inchangé toute l'année."
        ),
    },
    "boundary_static_very_low": {
        "en": (
            "Fixed threshold below which NIWIS classifies the value as "
            "\"very low\", unchanged throughout the year."
        ),
        "de": (
            "Fester Schwellenwert, unterhalb dessen NIWIS den Wert als "
            "„sehr niedrig“ einstuft, das ganze Jahr über unverändert."
        ),
        "fr": (
            "Seuil fixe en dessous duquel NIWIS classe la valeur comme « très "
            "basse », inchangé toute l'année."
        ),
    },
    "boundary_static_low": {
        "en": (
            "Fixed threshold below which NIWIS classifies the value as "
            "\"low\", unchanged throughout the year."
        ),
        "de": (
            "Fester Schwellenwert, unterhalb dessen NIWIS den Wert als "
            "„niedrig“ einstuft, das ganze Jahr über unverändert."
        ),
        "fr": (
            "Seuil fixe en dessous duquel NIWIS classe la valeur comme « basse "
            "», inchangé toute l'année."
        ),
    },
    "boundary_dynamic_extremely_low": {
        "en": (
            "Threshold below which NIWIS classifies the value as "
            "\"extremely low\" specifically for today's calendar day, "
            "adjusted for the time of year."
        ),
        "de": (
            "Schwellenwert, unterhalb dessen NIWIS den Wert speziell für "
            "den heutigen Kalendertag als „extrem niedrig“ einstuft, "
            "angepasst an die Jahreszeit."
        ),
        "fr": (
            "Seuil en dessous duquel NIWIS classe la valeur comme « extrêmement "
            "basse » spécifiquement pour le jour calendaire d'aujourd'hui, "
            "ajusté selon la période de l'année."
        ),
    },
    "boundary_dynamic_very_low": {
        "en": (
            "Threshold below which NIWIS classifies the value as "
            "\"very low\" specifically for today's calendar day, adjusted "
            "for the time of year."
        ),
        "de": (
            "Schwellenwert, unterhalb dessen NIWIS den Wert speziell für "
            "den heutigen Kalendertag als „sehr niedrig“ einstuft, "
            "angepasst an die Jahreszeit."
        ),
        "fr": (
            "Seuil en dessous duquel NIWIS classe la valeur comme « très basse "
            "» spécifiquement pour le jour calendaire d'aujourd'hui, ajusté "
            "selon la période de l'année."
        ),
    },
    "boundary_dynamic_low": {
        "en": (
            "Threshold below which NIWIS classifies the value as \"low\" "
            "specifically for today's calendar day, adjusted for the time "
            "of year."
        ),
        "de": (
            "Schwellenwert, unterhalb dessen NIWIS den Wert speziell für "
            "den heutigen Kalendertag als „niedrig“ einstuft, angepasst an "
            "die Jahreszeit."
        ),
        "fr": (
            "Seuil en dessous duquel NIWIS classe la valeur comme « basse » "
            "spécifiquement pour le jour calendaire d'aujourd'hui, ajusté selon "
            "la période de l'année."
        ),
    },
    "mq": {
        "en": "Mean discharge across the reference period (1991-2020).",
        "de": "Mittlerer Abfluss über den Referenzzeitraum (1991-2020).",
        "fr": "Débit moyen sur la période de référence (1991-2020).",
    },
    "mnq": {
        "en": "Mean of the annual lowest discharge values across the reference period.",
        "de": "Mittelwert der jährlichen niedrigsten Abflusswerte über den Referenzzeitraum.",
        "fr": (
            "Moyenne des débits annuels les plus bas sur la période de "
            "référence."
        ),
    },
    "nm7q": {
        "en": "Lowest 7-day mean discharge within the last 30 days.",
        "de": "Niedrigster 7-Tage-Mittelabfluss innerhalb der letzten 30 Tage.",
        "fr": (
            "Plus faible débit moyen sur 7 jours au cours des 30 derniers "
            "jours."
        ),
    },
    "nm30q": {
        "en": "Lowest 30-day mean discharge within the last 30 days.",
        "de": "Niedrigster 30-Tage-Mittelabfluss innerhalb der letzten 30 Tage.",
        "fr": (
            "Plus faible débit moyen sur 30 jours au cours des 30 derniers "
            "jours."
        ),
    },
    "mw": {
        "en": "Mean water level across the reference period (1991-2020).",
        "de": "Mittlerer Wasserstand über den Referenzzeitraum (1991-2020).",
        "fr": "Hauteur d'eau moyenne sur la période de référence (1991-2020).",
    },
    "mnw": {
        "en": "Mean of the annual lowest water level values across the reference period.",
        "de": "Mittelwert der jährlichen niedrigsten Wasserstandswerte über den Referenzzeitraum.",
        "fr": (
            "Moyenne des hauteurs d'eau annuelles les plus basses sur la "
            "période de référence."
        ),
    },
    "percent_of_mq": {
        "en": "Current value as a percentage of MQ (mean discharge) -- 100% means exactly average.",
        "de": "Aktueller Wert als Prozentsatz von MQ (mittlerer Abfluss) -- 100 % bedeutet genau durchschnittlich.",
        "fr": (
            "Valeur actuelle en pourcentage du MQ (débit moyen) -- 100 % "
            "correspond exactement à la moyenne."
        ),
    },
    "percent_of_mnq": {
        "en": "Current value as a percentage of MNQ (mean low discharge).",
        "de": "Aktueller Wert als Prozentsatz von MNQ (mittlerer Niedrigwasserabfluss).",
        "fr": "Valeur actuelle en pourcentage du MNQ (débit moyen d'étiage).",
    },
    "percent_of_mw": {
        "en": "Current value as a percentage of MW (mean water level) -- 100% means exactly average.",
        "de": "Aktueller Wert als Prozentsatz von MW (mittlerer Wasserstand) -- 100 % bedeutet genau durchschnittlich.",
        "fr": (
            "Valeur actuelle en pourcentage du MW (hauteur d'eau moyenne) -- "
            "100 % correspond exactement à la moyenne."
        ),
    },
    "percent_of_mnw": {
        "en": "Current value as a percentage of MNW (mean low water level).",
        "de": "Aktueller Wert als Prozentsatz von MNW (mittlerer Niedrigwasserstand).",
        "fr": (
            "Valeur actuelle en pourcentage du MNW (hauteur d'eau moyenne "
            "basse)."
        ),
    },
    "nq": {
        "en": "Lowest discharge recorded within the reference period (1991-2020).",
        "de": "Niedrigster im Referenzzeitraum (1991-2020) aufgezeichneter Abfluss.",
        "fr": (
            "Plus faible débit enregistré au cours de la période de référence "
            "(1991-2020)."
        ),
    },
    "median_q": {
        "en": "Median discharge across the reference period -- half of all values were higher, half lower.",
        "de": "Medianabfluss über den Referenzzeitraum -- die Hälfte aller Werte lag darüber, die Hälfte darunter.",
        "fr": (
            "Débit médian sur la période de référence -- la moitié des valeurs "
            "était plus haute, l'autre moitié plus basse."
        ),
    },
    "nw": {
        "en": "Lowest water level recorded within the reference period (1991-2020).",
        "de": "Niedrigster im Referenzzeitraum (1991-2020) aufgezeichneter Wasserstand.",
        "fr": (
            "Plus basse hauteur d'eau enregistrée au cours de la période de "
            "référence (1991-2020)."
        ),
    },
    "median_w": {
        "en": "Median water level across the reference period.",
        "de": "Medianwasserstand über den Referenzzeitraum.",
        "fr": "Hauteur d'eau médiane sur la période de référence.",
    },
    "min_q_calendar_day": {
        "en": "Lowest discharge ever recorded specifically on this calendar day, across the reference period.",
        "de": "Niedrigster jemals an genau diesem Kalendertag im Referenzzeitraum aufgezeichneter Abfluss.",
        "fr": (
            "Plus faible débit jamais enregistré précisément ce jour du "
            "calendrier, sur la période de référence."
        ),
    },
    "median_q_calendar_day": {
        "en": "Median discharge for this specific calendar day across the reference period -- a typical value for today's date.",
        "de": "Medianabfluss für genau diesen Kalendertag im Referenzzeitraum -- ein typischer Wert für das heutige Datum.",
        "fr": (
            "Débit médian pour ce jour précis du calendrier sur la période de "
            "référence -- une valeur typique pour la date du jour."
        ),
    },
    "max_q_calendar_day": {
        "en": "Highest discharge ever recorded specifically on this calendar day, across the reference period.",
        "de": "Höchster jemals an genau diesem Kalendertag im Referenzzeitraum aufgezeichneter Abfluss.",
        "fr": (
            "Plus fort débit jamais enregistré précisément ce jour du "
            "calendrier, sur la période de référence."
        ),
    },
    "median_w_calendar_day": {
        "en": "Median water level for this specific calendar day across the reference period.",
        "de": "Medianwasserstand für genau diesen Kalendertag im Referenzzeitraum.",
        "fr": (
            "Hauteur d'eau médiane pour ce jour précis du calendrier sur la "
            "période de référence."
        ),
    },
    "sum_d": {
        "en": "Number of days within the last 30 days classified as low-water days for this station.",
        "de": "Anzahl der Tage in den letzten 30 Tagen, die für diese Station als Niedrigwassertage eingestuft wurden.",
        "fr": (
            "Nombre de jours, parmi les 30 derniers, classés comme jours "
            "d'étiage pour cette station."
        ),
    },
    "sum_v": {
        "en": "Accumulated discharge deficit volume over the last 30 days -- how much water was \"missing\" compared to normal.",
        "de": "Kumuliertes Abflussdefizit-Volumen der letzten 30 Tage -- wie viel Wasser im Vergleich zum Normalzustand „fehlte“.",
        "fr": (
            "Volume cumulé du déficit de débit sur les 30 derniers jours -- la "
            "quantité d'eau qui « manquait » par rapport à la normale."
        ),
    },
    "below_glw": {
        "en": (
            "Whether the water level is currently above or below GlW "
            "(Gleichwertiger Wasserstand), a reference level used for "
            "waterway navigation. Only meaningful at federal waterway gauges."
        ),
        "de": (
            "Ob der Wasserstand aktuell über oder unter dem GlW "
            "(Gleichwertiger Wasserstand) liegt, einem Referenzpegel für "
            "die Binnenschifffahrt. Nur an Bundeswasserstraßen-Pegeln "
            "aussagekräftig."
        ),
        "fr": (
            "Indique si la hauteur d'eau est actuellement au-dessus ou en "
            "dessous du GlW (Gleichwertiger Wasserstand, « niveau équivalent "
            "»), un niveau de référence pour la navigation intérieure. "
            "Pertinent uniquement aux stations des voies navigables fédérales."
        ),
    },
    "days_below_glw": {
        "en": (
            "Number of consecutive days the water level has been below the "
            "GlW/RWN/BWu navigation reference levels. Only meaningful at "
            "federal waterway gauges."
        ),
        "de": (
            "Anzahl der aufeinanderfolgenden Tage, an denen der "
            "Wasserstand unter den Schifffahrts-Referenzpegeln "
            "GlW/RWN/BWu lag. Nur an Bundeswasserstraßen-Pegeln "
            "aussagekräftig."
        ),
        "fr": (
            "Nombre de jours consécutifs pendant lesquels la hauteur d'eau est "
            "restée sous les niveaux de référence de navigation GlW/RWN/BWu. "
            "Pertinent uniquement aux stations des voies navigables fédérales."
        ),
    },
    "depth_below_ground": {
        "en": (
            "Groundwater depth below the ground surface (Flurabstand) -- "
            "the distance from ground level down to the water table."
        ),
        "de": (
            "Grundwasser-Flurabstand -- der Abstand von der "
            "Geländeoberkante bis zum Grundwasserspiegel."
        ),
        "fr": (
            "Profondeur de la nappe sous la surface du sol (Flurabstand) -- la "
            "distance entre le niveau du sol et la surface de la nappe."
        ),
    },
}

_DECILE_TEMPLATE: Final = {
    "en": "{pct}th percentile of the historical discharge/water-level distribution for today's calendar day (reference period 1991-2020).",
    "de": "{pct}. Perzentil der historischen Abfluss-/Wasserstandsverteilung für den heutigen Kalendertag (Referenzzeitraum 1991-2020).",
    "fr": "Percentile {pct} de la distribution historique du débit / de la hauteur d'eau pour le jour calendaire d'aujourd'hui (période de référence 1991-2020).",
}


def sensor_description(key: str, language: str) -> str | None:
    """Return the glossary explanation for one sensor key, if any.

    Deciles (decile_pNN) are handled via a shared template rather than 11
    near-identical dict entries; every other key is looked up directly.
    Returns None for keys with no glossary entry (e.g. the primary value
    sensor, whose name/device model already carry enough context).
    """
    if key.startswith("decile_p"):
        percentile = key.removeprefix("decile_p")
        return _DECILE_TEMPLATE[language].format(pct=percentile)

    entry = SENSOR_GLOSSARY.get(key)
    return entry[language] if entry is not None else None
