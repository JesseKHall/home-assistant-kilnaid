"""Sensors for KilnAid."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import KilnAidRuntimeData
from .const import COOL_DEFAULT_AMBIENT, COOL_RATE_CEILING, COOL_TARGET
from .coordinator import KilnAidCoordinator
from .entity import KilnAidEntity
from .models import KilnData


@dataclass(frozen=True, kw_only=True)
class KilnAidSensorDescription(SensorEntityDescription):
    """Describe a KilnAid sensor."""

    value_fn: Callable[[KilnData], Any]
    exists_fn: Callable[[KilnData], bool] = lambda kiln: True


SENSORS: tuple[KilnAidSensorDescription, ...] = (
    KilnAidSensorDescription(
        key="temperature",
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda kiln: kiln.chamber_temperature,
    ),
    KilnAidSensorDescription(
        key="setpoint",
        translation_key="setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda kiln: kiln.setpoint,
    ),
    KilnAidSensorDescription(
        key="status",
        translation_key="status",
        value_fn=lambda kiln: kiln.mode,
    ),
    KilnAidSensorDescription(
        key="program",
        translation_key="program",
        value_fn=lambda kiln: kiln.program,
    ),
    KilnAidSensorDescription(
        key="segment",
        translation_key="segment",
        value_fn=lambda kiln: kiln.segment,
    ),
    KilnAidSensorDescription(
        key="firing_time",
        translation_key="firing_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda kiln: kiln.firing_seconds,
    ),
    KilnAidSensorDescription(
        key="hold_remaining",
        translation_key="hold_remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda kiln: kiln.hold_remaining_seconds,
    ),
    KilnAidSensorDescription(
        key="peak_temperature",
        translation_key="peak_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda kiln: kiln.peak_temperature,
    ),
    KilnAidSensorDescription(
        key="estimated_finish",
        translation_key="estimated_finish",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda kiln: kiln.estimated_finish,
    ),
    KilnAidSensorDescription(
        key="estimated_remaining",
        translation_key="estimated_remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda kiln: kiln.estimated_remaining_seconds,
    ),
    # Worked out from the firing archive, not the payload: see KilnAidSensor.
    KilnAidSensorDescription(
        key="estimated_cool",
        translation_key="estimated_cool",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda kiln: None,
    ),
    KilnAidSensorDescription(
        key="delay_remaining",
        translation_key="delay_remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda kiln: kiln.delay_remaining_seconds,
        exists_fn=lambda kiln: kiln.delay_remaining_seconds is not None,
    ),
    KilnAidSensorDescription(
        key="firing_started",
        translation_key="firing_started",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda kiln: kiln.firing_started_at,
    ),
    KilnAidSensorDescription(
        key="firing_ended",
        translation_key="firing_ended",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda kiln: kiln.firing_ended_at,
    ),
    KilnAidSensorDescription(
        key="no_load_voltage",
        translation_key="no_load_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda kiln: kiln.no_load_voltage,
        exists_fn=lambda kiln: kiln.no_load_voltage is not None,
    ),
    KilnAidSensorDescription(
        key="full_load_voltage",
        translation_key="full_load_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda kiln: kiln.full_load_voltage,
        exists_fn=lambda kiln: kiln.full_load_voltage is not None,
    ),
    KilnAidSensorDescription(
        key="total_firings",
        translation_key="total_firings",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda kiln: kiln.total_firings,
    ),
    KilnAidSensorDescription(
        key="last_update",
        translation_key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda kiln: kiln.updated_at,
    ),
    KilnAidSensorDescription(
        key="board_temperature",
        translation_key="board_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda kiln: kiln.diagnostic_number("board_t"),
        exists_fn=lambda kiln: kiln.diagnostic_number("board_t") is not None,
    ),
)


def _diagnostic_descriptions(kiln: KilnData) -> list[KilnAidSensorDescription]:
    descriptions: list[KilnAidSensorDescription] = []
    for zone in range(1, kiln.zone_count + 1):
        descriptions.extend(
            [
                KilnAidSensorDescription(
                    key=f"zone_{zone}_temperature",
                    translation_key="zone_temperature",
                    translation_placeholders={"zone": str(zone)},
                    device_class=SensorDeviceClass.TEMPERATURE,
                    state_class=SensorStateClass.MEASUREMENT,
                    # With one zone this duplicates "Temperature"; with more, the
                    # spread between zones is the thing worth seeing.
                    entity_registry_enabled_default=kiln.zone_count > 1,
                    value_fn=lambda data, zone=zone: data.temperature(zone),
                ),
                KilnAidSensorDescription(
                    key=f"zone_{zone}_current",
                    translation_key="zone_current",
                    translation_placeholders={"zone": str(zone)},
                    device_class=SensorDeviceClass.CURRENT,
                    native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
                    state_class=SensorStateClass.MEASUREMENT,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                    value_fn=lambda data, zone=zone: data.diagnostic_number(f"a{zone}"),
                    exists_fn=lambda data, zone=zone: (
                        data.diagnostic_number(f"a{zone}") is not None
                    ),
                ),
                KilnAidSensorDescription(
                    key=f"zone_{zone}_voltage",
                    translation_key="zone_voltage",
                    translation_placeholders={"zone": str(zone)},
                    device_class=SensorDeviceClass.VOLTAGE,
                    native_unit_of_measurement=UnitOfElectricPotential.VOLT,
                    state_class=SensorStateClass.MEASUREMENT,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                    value_fn=lambda data, zone=zone: data.diagnostic_number(f"v{zone}", 100),
                    exists_fn=lambda data, zone=zone: (
                        data.diagnostic_number(f"v{zone}") is not None
                    ),
                ),
            ]
        )
    return descriptions


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up KilnAid sensors."""
    runtime: KilnAidRuntimeData = entry.runtime_data
    coordinator = runtime.coordinator
    entities: list[KilnAidSensor] = []
    for serial, kiln in coordinator.data.items():
        descriptions = [*SENSORS, *_diagnostic_descriptions(kiln)]
        entities.extend(
            KilnAidSensor(coordinator, serial, description)
            for description in descriptions
            if description.exists_fn(kiln)
        )
    async_add_entities(entities)


class KilnAidSensor(KilnAidEntity, SensorEntity):
    """Representation of one KilnAid sensor."""

    entity_description: KilnAidSensorDescription

    def __init__(
        self,
        coordinator: KilnAidCoordinator,
        serial: str,
        description: KilnAidSensorDescription,
    ) -> None:
        super().__init__(coordinator, serial, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        kiln = self.kiln
        if kiln is None:
            return None
        if self.entity_description.key == "estimated_cool":
            estimate = self._cooling_estimate(kiln)
            return estimate[0] if estimate else None
        value = self.entity_description.value_fn(kiln)
        if value is None and self.entity_description.key == "firing_ended":
            return self._observed_end(kiln)
        return value

    def _cooling_estimate(self, kiln: KilnData) -> tuple[datetime, str] | None:
        """About when the kiln will be cool enough to open, and what that rests on.

        Only between the end of a firing and the target temperature. Rounded to
        five minutes: it is not better than that, and it moves on every poll.
        """
        base = kiln.updated_at
        if kiln.mode == "Firing" or base is None:
            return None
        unit = kiln.temperature_unit
        result = self.coordinator.history.archive.cooling_seconds(
            self.serial,
            COOL_TARGET[unit],
            COOL_DEFAULT_AMBIENT[unit],
            COOL_RATE_CEILING[unit],
        )
        if result is None:
            return None
        seconds, basis = result
        when = base + timedelta(seconds=seconds)
        when = when.replace(second=0, microsecond=0)
        when += timedelta(minutes=(2 - when.minute) % 5 - 2)
        return when, basis

    def _observed_end(self, kiln: KilnData) -> datetime | None:
        """The end this integration saw, for when the cloud has not flagged one.

        The cloud can leave `latest_firing.ended` false for hours after the
        controller reports Complete. Never while firing, and never an end that
        predates the firing the cloud is describing.
        """
        if kiln.mode == "Firing":
            return None
        started = kiln.firing_started_at
        end = self.coordinator.history.archive.latest_end(
            self.serial, started.timestamp() if started else None
        )
        return datetime.fromtimestamp(end, tz=timezone.utc) if end else None

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.device_class == SensorDeviceClass.TEMPERATURE:
            return self.kiln.temperature_unit if self.kiln else None
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.kiln is None:
            return None
        if self.entity_description.key == "program":
            return self.kiln.program_attributes
        if self.entity_description.key == "estimated_cool":
            estimate = self._cooling_estimate(self.kiln)
            return {
                "target": COOL_TARGET[self.kiln.temperature_unit],
                "basis": estimate[1] if estimate else None,
            }
        if self.entity_description.key != "status":
            return None
        return {
            "alarm": self.kiln.status.get("alarm"),
            "error_number": self.kiln.error_number,
            "error_text": self.kiln.error_text,
            "error_hint": self.kiln.error_hint,
            "time_remaining_raw": self.kiln.time_remaining_raw,
        }
