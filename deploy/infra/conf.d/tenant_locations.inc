# Locations shared by every tenant server block (subdomains and custom domains).
# ★★★ صفحة 404 المخصصة ★★★
error_page 404 /tenant_not_found.html;
location = /tenant_not_found.html {
    root /usr/share/nginx/html;
    internal;
}

# ★★★ صفحة تجاوز الحد (Storage limit) ★★★
error_page 402 /quota_exceeded.html;
location = /quota_exceeded.html {
    root /usr/share/nginx/html;
    internal;
}

# Trial ended (403) -- the customer must be promoted to Active.
error_page 403 /trial_expired.html;
location = /trial_expired.html {
    root /usr/share/nginx/html;
    internal;
}

# Trial banner script (injected into trial tenants' pages only).
location = /ms-trial-banner.js {
    root /usr/share/nginx/html;
    expires 1h;
}

# Under-restore maintenance (503) -- served during a restore swap window
error_page 503 /maintenance.html;
location = /maintenance.html {
    root /usr/share/nginx/html;
    internal;
}

# ★★★ WebSocket ★★★
location /websocket {
    proxy_pass http://odoo_websocket;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 86400s;
    proxy_send_timeout 86400s;
    proxy_buffering off;
}

# ★★★ Long Polling ★★★
location /longpolling/poll {
    proxy_pass http://odoo_websocket;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 86400s;
    proxy_buffering off;
}

# ★★★ الـ location الرئيسي مع التحقق ★★★
# Block Odoo database-management endpoints (defense in depth;
# list_db is already False). Regex location wins over prefix.
location ~ ^/web/database/(manager|create|duplicate|drop|restore|backup|change_password) { return 404; }

# Bot scanners (most of the traffic): close without answering.
location ~* (^/\.env|^/\.git|/wp-(admin|login|config|content|includes)|^/phpmyadmin|^/boaform|^/info\.php|^/docker-compose|\.php$|\.aspx?$|\.aspx?/|^/Bin/|ScreenConnect) { return 444; }


# Heavy requests (reports, exports, downloads): same gate as '/', own pool.
location ~ ^/(report/|web/export/|xlsx_reports?/) {
    if ($valid_tenant = 0) { return 404; }
    if ($maintenance_tenant) { return 503; }
    if ($suspended_tenant) { return 402; }
    if ($expired_tenant) { return 403; }
    limit_conn tenant_heavy_conn 2;
    limit_req zone=ip_rps burst=50 nodelay;
    proxy_pass http://$tenant_heavy_upstream;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 1200s;
}

location / {
    # التحقق من التينانت
    # HTTP/2 counts every parallel request as a connection: one page of one user
    # opens more than 20, so 8 refused normal customers with 429.
    limit_conn tenant_conn 80;
    limit_req zone=tenant_rps burst=200 nodelay;
    limit_req zone=ip_rps burst=100 nodelay;
    if ($valid_tenant = 0) {
        return 404;
    }
    if ($maintenance_tenant) {
        return 503;
    }
    # تجاوز حد التخزين -> صفحة الترقية
    if ($suspended_tenant) {
        return 402;
    }
    # انتهت الفترة التجريبية
    if ($expired_tenant) {
        return 403;
    }

    # trial tenants -> odoo_trial (small), everyone else -> odoo_web
    proxy_pass http://$tenant_upstream;
    proxy_set_header Accept-Encoding $ms_trial_ae;
    sub_filter '</body>' '$ms_trial_inject</body>';
    sub_filter_once on;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

# Public files only: module static files and asset bundles whose URL carries a hash.
# The host is part of the key, so tenants never share an entry. No cookie is sent.
location ~ "^/([a-z0-9_]+/static/|web/assets/([0-9]+/)?[0-9a-f]{7}/)" {
    if ($valid_tenant = 0) { return 404; }
    if ($maintenance_tenant) { return 503; }
    limit_req zone=ip_rps burst=400 nodelay;
    proxy_pass http://$tenant_upstream;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Cookie "";
    proxy_cache tenant_static;
    proxy_cache_key $host$request_uri;
    proxy_ignore_headers Cache-Control Expires Set-Cookie Vary;
    proxy_hide_header Set-Cookie;
    proxy_cache_valid 200 1h;
    proxy_cache_valid 404 10m;
    proxy_cache_lock on;
    proxy_cache_use_stale error timeout updating http_502 http_503 http_504;
    proxy_cache_background_update on;
    add_header X-Cache $upstream_cache_status;
    add_header X-Content-Type-Options "nosniff" always;
}
