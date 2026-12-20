#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


def parse_focal_mm(value):
  """Extract focal length in mm from an exiftool string like '15.1 mm'."""
  if value is None:
    return None
  match = re.search(r"(\d+(?:\.\d+)?)", str(value))
  return round(float(match.group(1))) if match else None


def focal_category(focal_35mm):
  """Classify 35mm-equivalent focal length into a standard field-of-view bucket."""
  if focal_35mm < 24:
    return "Ultrawide"
  if focal_35mm <= 35:
    return "Wide"
  if focal_35mm <= 70:
    return "Standard"
  if focal_35mm <= 200:
    return "Telephoto"
  return "SuperTelephoto"


def find_photos(directory):
  """Recursively find JPG and RAF files under directory."""
  extensions = {".jpg", ".raf"}
  return sorted(
      str(p)
      for p in directory.rglob("*")
      if p.is_file() and p.suffix.lower() in extensions
  )


def main():
  parser = argparse.ArgumentParser(
      description="Tag JPG and RAF photos recursively with Fujifilm/lens/focal metadata."
  )
  parser.add_argument(
      "directory",
      nargs="?",
      default=".",
      help="Directory to search recursively (default: current directory)",
  )
  args = parser.parse_args()

  root = Path(args.directory)
  if not root.is_dir():
    print(f"Error: '{root}' is not a directory.", file=sys.stderr)
    sys.exit(1)

  files = find_photos(root)
  if not files:
    print(f"No JPG or RAF files found in '{root}'.")
    return

  # 1. Fetch metadata for all files in a single exiftool call
  print(f"Reading metadata from {len(files)} files...")
  cmd = [
      "exiftool",
      "-j",
      "-FilmMode",
      "-Saturation",
      "-LensModel",
      "-FocalLength",
      "-FocalLengthIn35mmFormat",
  ] + files
  result = subprocess.run(cmd, capture_output=True, text=True, check=True)
  metadata = json.loads(result.stdout)

  # Group files by the exact tag string they need
  tag_groups = {}

  mono_pattern = re.compile(r"acros|monochrome|b&w", re.IGNORECASE)

  for entry in metadata:
    filename = entry.get("SourceFile")
    film_mode = entry.get("FilmMode")
    saturation = entry.get("Saturation")

    sim_value = None
    if film_mode:
      sim_value = film_mode
    elif saturation and mono_pattern.search(str(saturation)):
      sim_value = saturation

    tags = []
    if sim_value:
      tags.append(f"Fuji:{sim_value}")

    lens_model = entry.get("LensModel")
    if lens_model and str(lens_model).strip():
      tags.append(f"Lens:{str(lens_model).strip()}")

    focal_mm = parse_focal_mm(entry.get("FocalLength"))
    if focal_mm is not None:
      tags.append(f"Focal:{focal_mm}mm")

    focal_35mm = parse_focal_mm(entry.get("FocalLengthIn35mmFormat"))
    if focal_35mm is not None:
      tags.append(f"Focal35mm:{focal_35mm}mm")
      tags.append(f"FocalCategory:{focal_category(focal_35mm)}")

    if tags:
      tag_groups.setdefault(tuple(tags), []).append(filename)

  # 2. Apply tags in bulk batches (one exiftool command per unique tag set,
  #    so each file is rewritten only once)
  for tag_tuple, file_list in tag_groups.items():
    print(f"Applying {', '.join(tag_tuple)} to {len(file_list)} files...")
    tag_flags = []
    for tag_string in tag_tuple:
      tag_flags.extend([
          f"-XMP:Subject+={tag_string}",
          f"-IPTC:Keywords+={tag_string}",
      ])
    bulk_cmd = ["exiftool", "-overwrite_original", "-q"] + tag_flags + file_list
    subprocess.run(bulk_cmd, check=True)

  print("Done!")


if __name__ == "__main__":
  main()
