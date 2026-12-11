# Copyright 2026 Boopalan Jayaraman
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Geometry (PRD-10): distances, clearances, lengths, intersections and containment, on coordinates (Shapely).

Shapes are given as coordinates: a point (x, y), a path [(x, y), ...], an area [(x, y), ...] closed by itself. The
units are the drawing's; converting them is the script's, with the recorded scale."""

from __future__ import annotations

from typing import Any

from shapely.geometry import LineString, Point, Polygon


def shape(coordinates: Any, area: bool = False) -> Any:
  """A point, a path, or (area=True) an area, from coordinates."""
  if isinstance(coordinates[0], (int, float)):
    return Point(coordinates)
  return Polygon(coordinates) if area else LineString(coordinates)


def distance(first: Any, second: Any, first_area: bool = False, second_area: bool = False) -> float:
  """The shortest distance between two shapes (0 when they touch): a clearance."""
  return float(shape(first, first_area).distance(shape(second, second_area)))


def length(path: Any) -> float:
  """The length of a path along its segments."""
  return float(shape(path).length)


def inside(item: Any, area: Any) -> bool:
  """True when a point or a whole path lies inside an area."""
  return bool(shape(area, area=True).contains(shape(item)))


def intersects(first: Any, second: Any, first_area: bool = False, second_area: bool = False) -> bool:
  return bool(shape(first, first_area).intersects(shape(second, second_area)))
