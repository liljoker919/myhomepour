# App icons

`icon.svg` and `icon-maskable.svg` are the app icon: the same rocks-glass mark, the
maskable one full bleed with the drawing inside the 80% safe zone. They are listed in
the web app manifest (`core/templates/core/manifest.json`, served at
`/manifest.webmanifest`) and linked from `base.html`. SVG is scalable, so one file
covers every Android launcher size.

## Still to add: the raster icons for iOS

iOS ignores the manifest's icons and uses `<link rel="apple-touch-icon">`, which must
be a PNG. Export `icon-maskable.svg` (it has the padding iOS does not add) to:

| File | Size |
|---|---|
| `apple-touch-icon-180.png` | 180×180 |
| `icon-192.png` | 192×192 |
| `icon-512.png` | 512×512 |

```sh
# any one of these
rsvg-convert -w 180 -h 180 icon-maskable.svg -o apple-touch-icon-180.png
magick -background none icon-maskable.svg -resize 180x180 apple-touch-icon-180.png
inkscape icon-maskable.svg -w 180 -h 180 -o apple-touch-icon-180.png
```

Then add to `base.html`:

```html
<link rel="apple-touch-icon" href="{% static 'icons/apple-touch-icon-180.png' %}">
```

and the two PNGs to the manifest's `icons` list (`"sizes": "192x192"` / `"512x512"`,
`"type": "image/png"`, `"purpose": "maskable"`). Until then iOS falls back to a
screenshot of the page on the home screen. See #15 and #14.
