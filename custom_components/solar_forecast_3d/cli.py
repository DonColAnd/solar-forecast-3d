"""Run without Home Assistant: python -m custom_components.solar_forecast_3d.cli ..."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .forecast import Array, compute_forecast, download_weather
from .geo import Site, build_horizon


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lat", required=True, type=float)
    parser.add_argument("--lon", required=True, type=float)
    parser.add_argument("--radius", default=300, type=int)
    parser.add_argument("--panel-elevation", type=float)
    parser.add_argument("--wp", default=1000, type=float)
    parser.add_argument("--tilt", default=30, type=float)
    parser.add_argument("--azimuth", default=180, type=float)
    parser.add_argument("--ac-limit", type=float)
    parser.add_argument("--output", type=Path, default=Path("forecast.json"))
    parser.add_argument("--profile", type=Path, default=Path("profile.json"))
    args = parser.parse_args()
    site = Site(args.lat, args.lon, args.radius, args.panel_elevation)
    horizon = build_horizon(site)
    args.profile.write_text(json.dumps(asdict(horizon), indent=2))
    curve = compute_forecast(site, Array(args.wp, args.tilt, args.azimuth, args.ac_limit),
                             horizon, download_weather(site))
    args.output.write_text(curve.to_json(orient="index", date_format="iso"))
    print(f"DSM valid={horizon.valid_fraction:.1%}; max horizon={max(horizon.elevation_degrees):.1f}°")
    print(f"Forecast: {len(curve)} hours, files: {args.profile}, {args.output}")


if __name__ == "__main__":
    main()
