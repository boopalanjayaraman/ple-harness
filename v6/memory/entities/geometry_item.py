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

"""GeometryItem: one drawing or model element with its position."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GeometryItem:
  document_id: int
  kind: str                       # line, polyline, block, text, IFC element, ...
  layer: str                      # layer, or IFC class
  coordinates: list[list[float]]  # points in the drawing's units
  attributes: dict[str, Any] = field(default_factory=dict)   # text, block name, IFC properties, ...
