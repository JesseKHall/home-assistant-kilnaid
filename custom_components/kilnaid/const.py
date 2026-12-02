"""Constants for the KilnAid integration."""

from datetime import timedelta

DOMAIN = "kilnaid"
PLATFORMS = ["sensor", "binary_sensor"]

CONF_EMAIL = "email"
CONF_PASSWORD = "password"

DEFAULT_SCAN_INTERVAL = timedelta(minutes=2)

# "Cool enough to open": the usual figure, and what the estimate counts down to.
# Then the room temperature assumed when the firing's start was not seen, and the
# temperature above which a rate-based estimate is withheld. (°F, °C)
COOL_TARGET = {"°F": 125.0, "°C": 52.0}
COOL_DEFAULT_AMBIENT = {"°F": 70.0, "°C": 21.0}
COOL_RATE_CEILING = {"°F": 1000.0, "°C": 540.0}

LOGIN_URL = "https://bartinst-user-service-prod.herokuapp.com/login"
API_URL = "https://kiln.bartinst.com"

CLIENT_HEADERS = {
    "Content-Type": "application/json",
    "kaid-version": "kaid-plus",
    "x-app-name-token": "kiln-aid",
}
