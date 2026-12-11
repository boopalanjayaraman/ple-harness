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

"""Search over a map (PRD-10): the cheapest path on a grid of cells, around blocked cells, with extra cost on some
cells (crossings, protection zones), by Dijkstra (networkx).

Moving into a cell costs 1, plus the cell's extra cost; moves are up, down, left and right."""

from __future__ import annotations

import networkx as nx

from .entities import PathResult


def cheapest_path(width: int, height: int, start: tuple[int, int], goal: tuple[int, int],
                  blocked: set[tuple[int, int]] | None = None,
                  extra: dict[tuple[int, int], float] | None = None) -> PathResult:
  """The cheapest path from start to goal; raises nx.NetworkXNoPath when blocked cells cut it off."""
  # 1. The grid, without the blocked cells.
  grid = nx.grid_2d_graph(width, height)
  grid.remove_nodes_from(blocked or set())

  # 2. Each move costs 1 plus the extra cost of the cell it enters.
  extra = extra or {}
  def weight(a: tuple[int, int], b: tuple[int, int], _: dict) -> float:
    return 1.0 + float(extra.get(b, 0.0))
  path = nx.dijkstra_path(grid, start, goal, weight=weight)
  cost = sum(weight(a, b, {}) for a, b in zip(path, path[1:]))
  return PathResult(path=[tuple(p) for p in path], cost=cost)
