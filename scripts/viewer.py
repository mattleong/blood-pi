#!/usr/bin/env python3
"""Embed the pinned Pi browser assets. Pass a Pi source checkout to build offline."""

from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import re
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
REV = (ROOT / "UPSTREAM").read_text().splitlines()[1]
FOLDER = "packages/coding-agent/src/core/export-html"
HASHES = {
    "template.css": "c9d26cc314336192021d604c0f1a4a63115172b24d03500571379f9172c06fc9",
    "template.html": "47d208235b066c856dae69c60281a3b99d164b99be9b81153d880375c9327105",
    "template.js": "b529fa27c56936a8eed962bf0e666c7adf96eb133b309babcc7205b8b23b427e",
    "vendor/highlight.min.js": "837a6fa5b0c736b52bbde2b2b6190f305da3fc9ed41681db5321507057b5c846",
    "vendor/marked-cjk-friendly.min.js": "93d2c938754cb24eef5b9ffecc268a98ef6beeb75dad614b0e874176aeeba565",
    "vendor/marked.min.js": "438eedfcf932a414d0d0bfeea32dc365c063563b8ca713b4687fc8f8b501e5e4",
}


def fetch(name):
    if len(sys.argv) == 2:
        data = (Path(sys.argv[1]) / FOLDER / name).read_bytes()
    else:
        url = f"https://raw.githubusercontent.com/earendil-works/pi/{REV}/{FOLDER}/{name}"
        with urlopen(url, timeout=20) as response:
            data = response.read()
    if sha256(data).hexdigest() != HASHES[name]:
        raise ValueError("unexpected Pi asset " + name)
    return data.decode()


def action(match):
    # Inline event handlers would require unsafe-inline. Convert all eight
    # in the original to names handled by one trusted, hashed script.
    routine = match.group(1)
    if routine == "downloadSessionJson()":
        return 'data-vamp="download"'
    if "this.classList.toggle" not in routine:
        raise ValueError(routine)
    return 'data-vamp="params-expanded"' if "params-expanded" in routine else 'data-vamp="expanded"'


def embed():
    viewer = fetch("template.html")
    css = fetch("template.css")
    for key, role in [("BODY_BG", "Page"), ("CONTAINER_BG", "Card"), ("INFO_BG", "Info")]:
        css = css.replace("{{" + key + "}}", "var(--export" + role + "Bg)")
    viewer = viewer.replace("{{CSS}}", css)
    js, count = re.subn(r'onclick="([^"]+)"', action, fetch("template.js"))
    if count != 8:
        raise ValueError("Pi viewer changed")
    # A provider may reuse an id. Resolve results only on the selected path,
    # associating each assistant block with its own completion. Re-render just
    # the affected assistant nodes on branch changes.
    start = js.index("function findToolResult(")
    end = js.index("function formatExpandableOutput(", start)
    js = js[:start] + """
      const completions = new WeakMap()
      function connectTools(path) {
        const pending = new Map()
        for (const entry of path) {
          const msg = entry.message
          if (entry.type !== 'message') continue
          if (msg.role === 'assistant') {
            pending.clear()
            for (const block of msg.content) {
              if (block.type !== 'toolCall') continue
              pending.set(block.id, block)
              completions.delete(block)
              entryCache.delete(entry.id)
            }
          } else if (msg.role === 'toolResult') {
            const call = pending.get(msg.toolCallId)
            if (call && (!msg.toolName || call.name === msg.toolName)) {
              completions.set(call, entry)
              pending.delete(msg.toolCallId)
            }
          }
        }
      }

      """ + js[end:]
    js = js.replace("const path = getPath(targetId);", "const path = getPath(targetId); connectTools(path);")
    js = js.replace("const result = findToolResult(call.id);", """
        const matched = completions.get(call)
        const result = matched?.message
        const preview = matched && Object.hasOwn(data.previewsByEntry || {}, matched.id)
          ? data.previewsByEntry[matched.id] : undefined
    """)
    js = js.replace("const rendered = renderedTools?.[call.id];", "const rendered = preview || renderedTools?.[call.id];")
    js = js.replace("html += renderNestedCalls();", """
        if (!preview?.nested) html += renderNestedCalls()
        if (name !== 'read') html += renderResultImages()
    """)
    js = js.replace("tool-call-${escapeHtml(call.id)}", "tool-call-${escapeHtml(matched?.id || call.id)}")
    js = js.replace("tool-call-${entry.message.toolCallId}", "tool-call-${entry.id}")
    # The shipped template has a placeholder for image expansion. Use a
    # native dialog for focus management, Escape and modal tapping.
    viewer = viewer.replace('<div id="image-modal" class="image-modal">',
                            '<dialog id="image-modal" aria-label="Attachment preview">')
    viewer = viewer.replace('<img id="modal-image" src="" alt="">\n    </div>',
                            '<img id="modal-image" alt="Attachment"><button type="button" '
                            'aria-label="Close preview">×</button></dialog>')
    if "</dialog>" not in viewer:
        raise ValueError("missing attachment preview")
    viewer = viewer.replace("</style>", """
      .tool-header.ansi-rendered { white-space:pre-wrap; overflow-wrap:anywhere }
      .tool-header[data-vamp] { position:relative; padding-right:2em; cursor:pointer }
      .tool-header[data-vamp]::after { position:absolute; right:0; content:'▸'; color:var(--muted) }
      .tool-header[data-vamp][aria-expanded="true"]::after { content:'▾' }
      .tool-header[data-vamp]:focus-visible { outline:2px solid var(--accent); outline-offset:3px }
      .tool-image, .message-image { cursor:zoom-in }
      #image-modal { border:none; background:transparent; margin:auto; padding:4px; overflow:visible }
      #image-modal::backdrop { background:rgba(0,0,0,.85) }
      #modal-image { cursor:zoom-out; display:block; max-width:90vw; max-height:82vh; object-fit:contain }
      #image-modal button { position:fixed; right:12px; top:12px; background:#18181f; color:white;
          border:1px solid #aaaaaa; border-radius:8px; width:42px; height:42px; font-size:25px; cursor:pointer }
      #image-modal button:focus-visible { outline:2px solid white }
    </style>""")
    for cls in ("tool-image", "message-image"):
        js = js.replace(f'class="{cls}"', f'class="{cls}" role="button" alt="Open attachment" tabindex="0"')
    js = js.replace("navigateTo(leafId, 'target', entry.id);",
                    "navigateTo(leafId, 'target', entry.id); if (isMobileLayout()) closeSidebar();")
    js = js.replace("const leafId = urlLeafId || defaultLeafId;",
                    "const leafId = urlLeafId && entries.some(e => e.id === urlLeafId) ? urlLeafId : defaultLeafId;")
    js = js.replace("while (current) {", "let steps = entries.length; while (current && steps-- > 0) {")
    js = js.replace("el.classList.toggle('expanded', toolOutputsExpanded);",
                    "el.classList.toggle('expanded', toolOutputsExpanded); syncDisclosure(el);")
    js += """
function syncDisclosure(el) {
  if (!el.matches('.tool-output.ansi-rendered.expandable')) return
  const header = el.previousElementSibling
  if (!header?.classList.contains('tool-header')) return
  header.tabIndex = 0
  header.dataset.vamp = 'preview'
  header.setAttribute('role', 'button')
  header.setAttribute('aria-expanded', String(el.classList.contains('expanded')))
}
const modal = document.getElementById('image-modal')
const photo = document.getElementById('modal-image')
modal.addEventListener('click', () => modal.close())
modal.addEventListener('cancel', event => { event.preventDefault(); modal.close() })
modal.addEventListener('close', () => photo.removeAttribute('src'))
document.addEventListener('keydown', event => {
  if (modal.open) {
    event.stopImmediatePropagation()
    return
  }
  if (event.target.matches('.message-image,.tool-image,[data-vamp="preview"]') && ['Enter', ' '].includes(event.key)) {
    event.preventDefault()
    event.target.click()
  }
}, true)
document.addEventListener('click', event => {
  if (event.target.matches('.message-image,.tool-image')) {
    photo.src = event.target.src
    modal.showModal()
  }
})
document.addEventListener('click', event => {
  const item = event.target.closest('[data-vamp]')
  if (!item || event.target.closest('a,.copy-link-btn') || window.getSelection().toString()) return
  if (item.dataset.vamp === 'download') return window.downloadSessionJson()
  if (item.dataset.vamp === 'preview') return item.nextElementSibling.click()
  item.classList.toggle(item.dataset.vamp)
  syncDisclosure(item)
})
"""
    viewer = viewer.replace("{{JS}}", js)
    for tag, source in [("MARKED", "marked"), ("MARKED_CJK_FRIENDLY", "marked-cjk-friendly"),
                        ("HIGHLIGHT", "highlight")]:
        viewer = viewer.replace("{{" + tag + "_JS}}", fetch("vendor/" + source + ".min.js"))
    scripts = re.findall(r"<script>(.*?)</script>", viewer, re.S)
    if len(scripts) != 4 or any("</script" in body.lower() for body in scripts):
        raise ValueError("unexpected script boundaries")
    hashes = ["'sha256-" + b64encode(sha256(body.encode()).digest()).decode() + "'" for body in scripts]
    policy = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; "
              "form-action 'none'; script-src " + " ".join(hashes))
    viewer = viewer.replace("<title>Session Export</title>",
                            f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n  '
                            '<title>{{TITLE}}</title>')
    viewer = viewer.replace("<body>", "<body>\n  <noscript>{{READABLE}}</noscript>")
    licenses = [ROOT / "LICENSE", *sorted((ROOT / "runtime/licenses").glob("*.txt"))]
    for license_file in licenses:
        viewer += "\n<!-- " + license_file.stem + "\n" + license_file.read_text().replace("--", "- -") + "\n-->\n"
    # Split after the data element. Never run a second template substitution
    # over user content, or scan the full library strings on every export.
    chunks = re.split(r"{{(?:TITLE|THEME_VARS|READABLE|SESSION_DATA)}}", viewer)
    if len(chunks) != 5:
        raise ValueError("missing insertion point")
    result = [f"// Generated by scripts/viewer.py from Pi {REV}. See THIRD_PARTY_NOTICES.", "namespace vampyre.viewer\n"]
    for label, part in zip(["HEAD", "TITLE", "STYLES", "CONTROLS", "SCRIPTS"], chunks):
        if '"####' in part:
            raise ValueError("raw literal delimiter in template")
        result.append('pub const ' + label + ': str = r####"' + part + '"####')
    (ROOT / "src/session/viewer/assets.blood").write_text("\n".join(result) + "\n")


if __name__ == "__main__":
    embed()
