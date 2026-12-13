"""Tests for shared non-entity localization helpers."""

from unittest.mock import MagicMock

import pytest

from custom_components.hydro_monitor.localization import (
    device_model,
    measurement_type_name,
    resolve_language,
)
from custom_components.hydro_monitor.models import HydroMeasurementType


@pytest.mark.parametrize(
    ("configured_language", "expected"),
    [
        ("de", "de"),
        ("de-DE", "de"),
        ("en", "en"),
        ("en-US", "en"),
        ("fr", "fr"),
        ("fr-FR", "fr"),
        ("fr-CH", "fr"),
        ("es", "en"),  # not translated: English
        (None, "en"),
        ("", "en"),
    ],
)
def test_resolve_language(configured_language: str | None, expected: str) -> None:
    """Test language resolution: base-language extraction and safe fallback."""
    hass = MagicMock()
    hass.config.language = configured_language

    assert resolve_language(hass) == expected


def test_resolve_language_without_hass() -> None:
    """Test the defensive fallback for a missing/None hass (e.g. test doubles)."""
    assert resolve_language(None) == "en"


@pytest.mark.parametrize(
    ("measurement_type", "language", "expected"),
    [
        (HydroMeasurementType.DISCHARGE, "en", "Discharge"),
        (HydroMeasurementType.DISCHARGE, "de", "Abfluss"),
        (HydroMeasurementType.WATER_LEVEL, "de", "Wasserstand"),
        (HydroMeasurementType.GROUNDWATER_LEVEL, "de", "Grundwasserstand"),
        (HydroMeasurementType.SPRING_DISCHARGE, "de", "Quellschüttung"),
        (HydroMeasurementType.DISCHARGE, "fr", "Débit"),
        (HydroMeasurementType.WATER_LEVEL, "fr", "Hauteur d'eau"),
        (HydroMeasurementType.GROUNDWATER_LEVEL, "fr", "Niveau de la nappe"),
        (HydroMeasurementType.SPRING_DISCHARGE, "fr", "Débit de source"),
    ],
)
def test_measurement_type_name(
    measurement_type: HydroMeasurementType, language: str, expected: str
) -> None:
    """Test the localized measurement type names used outside entity names."""
    assert measurement_type_name(measurement_type, language) == expected


def test_device_model() -> None:
    """Test the composed device model string in both supported languages."""
    assert (
        device_model(HydroMeasurementType.DISCHARGE, "en")
        == "Hydrological monitoring station (Discharge)"
    )
    assert (
        device_model(HydroMeasurementType.DISCHARGE, "de")
        == "Hydrologische Messstelle (Abfluss)"
    )
    assert (
        device_model(HydroMeasurementType.DISCHARGE, "fr")
        == "Station de mesure hydrologique (Débit)"
    )


# --- the translation files and texts keep to each other ---------------------------------

import json  # noqa: E402
import re  # noqa: E402
from pathlib import Path  # noqa: E402

from custom_components.hydro_monitor.localization import (  # noqa: E402
    DEVICE_MODEL_LABEL,
    MEASUREMENT_TYPE_NAMES,
    SUPPORTED_LANGUAGES,
)
from custom_components.hydro_monitor.sensor_glossary import (  # noqa: E402
    SENSOR_GLOSSARY,
    sensor_description,
)

TRANSLATIONS = (
    Path(__file__).resolve().parent.parent
    / "custom_components"
    / "hydro_monitor"
    / "translations"
)


def _leaves(node: dict, path: str = "") -> dict[str, str]:
    leaves: dict[str, str] = {}

    for key, value in node.items():
        if isinstance(value, dict):
            leaves.update(_leaves(value, f"{path}{key}."))
        else:
            leaves[f"{path}{key}"] = value

    return leaves


def _translation(language: str) -> dict[str, str]:
    return _leaves(json.loads((TRANSLATIONS / f"{language}.json").read_text("utf-8")))


def test_every_supported_language_has_a_translation_file() -> None:
    for language in SUPPORTED_LANGUAGES:
        assert (TRANSLATIONS / f"{language}.json").exists()


@pytest.mark.parametrize("language", ["de", "fr"])
def test_translations_have_the_same_keys_as_english(language: str) -> None:
    """Test nothing is missing or left over, and no text is empty."""
    english, other = _translation("en"), _translation(language)

    assert set(other) == set(english)
    assert all(text.strip() for text in other.values())


@pytest.mark.parametrize("language", ["de", "fr"])
def test_translations_keep_the_placeholders(language: str) -> None:
    """Test {measurement_type} and friends survive the translation."""
    english, other = _translation("en"), _translation(language)

    for key, text in english.items():
        assert set(re.findall(r"\{\w+\}", text)) == set(
            re.findall(r"\{\w+\}", other[key])
        ), key


def test_french_is_really_french() -> None:
    """Test no French text is just a copy of the English one.

    The exceptions are words that are the same in both languages.
    """
    english, french = _translation("en"), _translation("fr")
    copies = {key for key, text in french.items() if text == english[key]}

    assert copies == {
        "title",  # the integration's name
        "config.step.station.data.station_id",  # "Station"
        "entity.sensor.water_level_trend.state.stable",  # "Stable"
        "entity.sensor.history_class.state.normal",  # "Normal"
    }


def test_the_localization_tables_cover_every_supported_language() -> None:
    for language in SUPPORTED_LANGUAGES:
        assert DEVICE_MODEL_LABEL[language]
        assert set(MEASUREMENT_TYPE_NAMES[language]) == set(HydroMeasurementType)


@pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
def test_every_glossary_entry_exists_in_every_language(language: str) -> None:
    """Test a sensor's explanation never fails for a supported language."""
    for key, entry in SENSOR_GLOSSARY.items():
        assert entry[language].strip(), key

    assert "30" in sensor_description("decile_p30", language)


def test_the_enum_states_of_french_match_the_english_ones() -> None:
    english, french = _translation("en"), _translation("fr")
    states = [key for key in english if ".state." in key]

    assert states and all(key in french for key in states)
