# Performance

Measured on 23 Dec 2026 on the development machine. The scores are **estimates**: computed from the
published Lighthouse 12 weights and curves with headless Chrome over CDP. Lighthouse itself was not run.
Phone: 412x823, CPU 4x slower, 1.6 Mbps, 150 ms added to each request, empty browser cache, warm server
cache, text compressed with gzip level 6 by a small local proxy that stands in for Nginx.

| Phone | Score | FCP | LCP | CLS | Blocking time | Transferred |
|---|---|---|---|---|---|---|
| Home, Arabic | 61 -> **83** (71) | 3.0 -> 2.4 s | 5.1 -> 3.6 s | 0.014 -> 0.000 | 500 -> 198 (579) ms | 1070 -> 937 KB |
| Home, English | 52 -> **81** (79) | 3.4 -> 2.2 s | 4.3 -> 3.2 s | 0.001 -> 0.000 | 1549 -> 400 (471) ms | 970 -> 806 KB |
| Service, English | 60 -> **89** (74) | 3.0 -> 2.5 s | 3.5 -> 2.9 s | 0.002 -> 0.000 | 1368 -> 189 (699) ms | 885 -> 758 KB |
| Service, Arabic | - -> **70** (70) | - -> 2.5 s | - -> 3.3 s | 0.022 -> 0.000 | 1750 -> 739 (741) ms | 987 -> 890 KB |
| /work | 57 -> **91** (79) | 3.4 -> 2.3 s | 3.7 -> 2.7 s | 0.002 -> 0.000 | 1379 -> 155 (562) ms | 1175 -> 1070 KB |
| Article | 48 -> **73** (60) | 4.0 -> 3.1 s | 4.7 -> 4.0 s | 0.000 -> 0.000 | 1391 -> 322 (853) ms | 986 -> 878 KB |
| /support | 53 -> **89** (78) | 2.9 -> 2.3 s | 4.6 -> 3.1 s | 0.001 -> 0.000 | 1448 -> 169 (526) ms | 992 -> 850 KB |
| /industries | 58 -> **76** (76) | 2.7 -> 2.3 s | 4.8 -> 3.3 s | 0.000 -> 0.000 | 823 -> 532 (532) ms | 1126 -> 863 KB |
| /blog | 69 -> **67** (67) | 3.6 -> 3.2 s | 6.0 -> 3.9 s | 0.001 -> 0.000 | 89 -> 561 (561) ms | 907 -> 914 KB |

| Desktop | Score | FCP | LCP | Blocking time | Transferred |
|---|---|---|---|---|---|
| Home, Arabic | 54 -> **92** (92) | 2.3 -> 1.2 s | 2.7 -> 1.3 s | 372 -> 0 (71) ms | 1231 -> 967 KB |
| Home, English | 58 -> **97** (97) | 2.2 -> 0.7 s | 2.3 -> 0.9 s | 415 -> 3 (23) ms | 1130 -> 837 KB |
| Service, English | 84 -> **97** (97) | 1.2 -> 0.8 s | 1.2 -> 0.8 s | 264 -> 21 (21) ms | 875 -> 748 KB |
| /work | 88 -> **97** (97) | 1.0 -> 0.7 s | 1.0 -> 0.7 s | 246 -> 0 (33) ms | 1168 -> 1062 KB |

How to read it: median of three runs after the change. Before: three runs for the two home pages, the English
service page and /work, one run for the others and for desktop. The first score follows the moment Lighthouse
stops watching; the number in brackets counts all blocking time that was seen, including Odoo's large script that
now starts later. The machine was in use by other programs, so single values move by some 10 points, and the
first Arabic service measurement was lost because the machine went to sleep. The chat was off in both.

## What was done

- Fonts are our own files (`static/fonts`, SIL Open Font License), one variable file per script. Nothing is
  asked from Google. `views/head.xml` preloads the one the page language needs.
- The 76 KB icon font is no longer preloaded; pages that show one of its icons still fetch it.
- Odoo's 500 KB script is fetched right after the page, runs at the first touch, scroll, key or mouse move (or
  3.5 seconds after loading), and starts its modules in slices of about 25 ms. Signed-in people and the
  website editor get Odoo's standard way. To switch it off, remove the two `sh-gate` parts of `views/head.xml`.
- Pictures: 800 (and 1200) pixel files beside the large ones in `sameh_content/static/src/img`, 640 pixel files
  for the moving strip, `srcset` and `sizes` everywhere. A new picture that ships with a module needs the same
  sizes, or no `srcset`.
- Uploads: services, projects, industries and countries use `WebpImage` (`sameh_seo/webp.py`). PNG and JPEG
  become WebP when they are saved, and every size is really resized; Odoo leaves WebP uploads in full size.
- `css/speed.css`: sections below the first screen are drawn when the visitor gets near them
  (`content-visibility`). Off while editing.
- The map prepares its drawing only when it is about to be seen.

## Loading state: `sh-wait`

Put it on the box that will hold the picture, frame or answer; take it off when the content is there.

    <div class="sh-wait">...</div>             gold ring in the middle
    <div class="sh-wait sh-shine">...</div>    soft light passing over the box
    <span class="sh-wait sh-small">...</span>  small ring

It draws on `::after`, so nothing moves; the box needs its final size (`aspect-ratio` or `min-height`). A
picture that is a direct child covers the ring by itself, no script needed. Reduced motion is respected.
Project pictures use it. Live website frames and the chat keep the loading signs they already had.

## Production settings (not applied, not proven here)

Nginx, inside `http` and the site's `server`:

    listen 443 ssl;
    http2 on;                       # nginx 1.25.1 or newer; before: listen 443 ssl http2;

    gzip on;
    gzip_comp_level 6;
    gzip_min_length 1000;
    gzip_vary on;
    gzip_proxied any;
    gzip_types text/css application/javascript text/javascript application/json image/svg+xml text/xml application/xml;
    # Brotli saves some more, only if the ngx_brotli module is installed:
    # brotli on; brotli_comp_level 5; brotli_types (same list);

    proxy_buffering on;
    proxy_buffers 16 64k;
    proxy_buffer_size 64k;

    proxy_cache_path /var/cache/nginx/odoo levels=1:2 keys_zone=odoo:20m max_size=2g inactive=30d use_temp_path=off;

    location ~ ^/(web/assets/|[^/]+/static/) {
        proxy_pass http://odoo;
        proxy_set_header Host $host;
        proxy_cache odoo;
        proxy_cache_key $scheme$host$request_uri;
        proxy_cache_valid 200 7d;
        proxy_ignore_headers Set-Cookie;
        proxy_hide_header Set-Cookie;
    }

- Compression is the one that matters most: the stylesheet is about 900 KB plain and 127 KB with gzip, the large
  script 2.1 MB plain and 510 KB with gzip. Without it the results above do not hold.
- Cache headers: Odoo already sends one year, immutable, for `/web/assets` and for `/web/image?unique=`, and seven
  days for module files. Do not shorten them. Do not cache `/web/image` in Nginx: some pictures are private.
- Never cache the pages themselves in Nginx or a CDN: each answer sets a session cookie. Odoo keeps its own cache
  of the website pages for visitors.
- The key above contains the host name, because every customer of the platform has its own `/web/assets`.
- Workers: `workers = 2 x CPU cores + 1` as an upper limit, about 1 GB of memory for each heavy worker,
  `max_cron_threads = 1`, `proxy_mode = True`, and `/websocket` sent to the gevent port. With `workers = 0` one
  slow request delays everybody.
- CDN: the site setting "Content Delivery Network" can serve `/web/assets`, `/web/image` and static files from a
  CDN. Worth it when visitors are far from the server; measure first.

Only a measurement on the live address (PageSpeed Insights) shows the effect of HTTP/2, TLS, distance to the
server, real compression, workers under load and a CDN.

## What is left

- The stylesheet: about 86 of 900 KB are used on a page. It is one shared Odoo file with Bootstrap and every
  building block; splitting it would break the editor.
- The large script: about 800 KB of 2.1 MB are used. Same reason.
- The favicon is 47 KB, because Odoo stores it as a 256 pixel ICO file. It does not delay the page.
- Client photos and logos in `sameh_testimonials` are not converted to WebP; Odoo resizes PNG and JPEG there.
