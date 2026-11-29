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

"""drawings: see a page of a drawing (PDF or image), or a zoomed part of it, as an image the model looks at. Its
text and labels come from `read` (for a DXF drawing, `read` gives its layers and text)."""

from __future__ import annotations

import shlex
from typing import Any

from ..entities import Tool, ToolResult
from . import param

RENDER = r'''
import sys
src, page, box, out = sys.argv[1], int(sys.argv[2]), [float(v) for v in sys.argv[3].split(",")], sys.argv[4]
if src.lower().endswith(".pdf"):
    import fitz
    p = fitz.open(src)[page - 1]
    r = p.rect
    clip = fitz.Rect(r.x0 + box[0] * r.width, r.y0 + box[1] * r.height, r.x0 + box[2] * r.width, r.y0 + box[3] * r.height)
    z = 1600 / max(clip.width, clip.height)
    p.get_pixmap(matrix=fitz.Matrix(z, z), clip=clip).save(out)
else:
    from PIL import Image
    im = Image.open(src)
    w, h = im.size
    im = im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
    f = 1600 / max(im.size)
    im.resize((max(1, int(im.size[0] * f)), max(1, int(im.size[1] * f)))).convert("RGB").save(out, "PNG")
print("ok")
'''


async def view_page(state: Any, args: dict[str, Any]) -> ToolResult:
  """Renders the page (or the zoomed box) in the container and returns it as an image."""
  page, box = int(args.get("page") or 1), (args.get("box") or "0,0,1,1").replace(" ", "")
  out = state.path("img", state.new_id("page") + ".png")
  await state.session.write_file(state.path("code", "render.py"), RENDER)
  res = await state.sh(f"python3 -I {shlex.quote(state.path('code', 'render.py'))} "
                       f"{shlex.quote(state.resolve(args['path']))} {page} {shlex.quote(box)} {shlex.quote(out)}", 180)
  if not res.strip().endswith("ok"):
    return ToolResult(f"error: the page could not be shown: {res[-500:]}")
  return ToolResult(f"{args['path']} page {page} (box {box}) is shown below.", images=[await state.session.read_file(out)])


TOOLS = [
    Tool("view_page", "See one page of a PDF or an image file as an image. To read small labels and dimensions, zoom "
         "with box = 'x0,y0,x1,y1', fractions of the page from the top left (e.g. '0.5,0.5,1,1' is the bottom right "
         "quarter).", {"path": param("the file"), "page": param("page number, from 1", "integer"),
                       "box": param("the part to see")}, ["path"], view_page),
]
