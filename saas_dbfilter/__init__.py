import logging
import time
from contextlib import closing

import odoo
import odoo.http as _http
import odoo.service.db as _dbsvc

from . import controllers

_logger = logging.getLogger(__name__)


def _list_dbs_by_connect(force=False):
    """Core list_dbs(), but enumerating databases the current role may CONNECT
    to instead of only those it owns. Everything else matches core exactly."""
    if not odoo.tools.config['list_db'] and not force:
        raise odoo.exceptions.AccessDenied()

    if not odoo.tools.config['dbfilter'] and odoo.tools.config['db_name']:
        return sorted(odoo.tools.config['db_name'])

    chosen_template = odoo.tools.config['db_template']
    templates_list = tuple({'postgres', chosen_template})
    db = odoo.sql_db.db_connect('postgres')
    with closing(db.cursor()) as cr:
        try:
            cr.execute(
                "select datname from pg_database "
                "where has_database_privilege(current_user, datname, 'CONNECT') "
                "and not datistemplate and datallowconn and datname not in %s "
                # quarantine: restore / verification work databases (vfy_*, rst_*)
                # are invisible to Odoo -- no cron, no web access -- until the
                # control plane has neutralized and renamed them.
                "and datname !~ '^(vfy|rst)_' "
                "order by datname", (templates_list,))
            return [name for (name,) in cr.fetchall()]
        except Exception:
            _logger.exception('Listing databases failed:')
            return []


# Patch at import time (module is on server_wide_modules, so this runs at
# startup in every process, before any request is served).
_dbsvc.list_dbs = _list_dbs_by_connect
_logger.info("saas_dbfilter: list_dbs patched (enumerate by CONNECT privilege)")


# Every request without a logged-in session asks for the database list, and Odoo
# never pools connections to "postgres": each one paid a new TCP + TLS + SCRAM
# handshake to the database server (30-90 ms). The HTTP layer now reuses the list
# for a short time. list_dbs() itself stays uncached: cron and provisioning must
# always see the real list.
DB_LIST_TTL = 60.0       # seconds a list is reused
DB_LIST_MISS_TTL = 1.0   # a host with no match refreshes at most this often

_core_db_list = _http.db_list
_db_list_cache = {"at": None, "dbs": []}


def _cached_db_list(force=False, host=None):
    """odoo.http.db_list() with a per-process cache of the forced list.

    A host that matches nothing refreshes the list, so a tenant created a moment
    ago is found at once. force=False keeps the core behaviour (list_db check)."""
    if not force:
        return _core_db_list(force=force, host=host)
    now = time.monotonic()
    age = None if _db_list_cache["at"] is None else now - _db_list_cache["at"]
    if age is not None and age < DB_LIST_TTL:
        found = _http.db_filter(_db_list_cache["dbs"], host)
        if found or age < DB_LIST_MISS_TTL:
            return found
    try:
        dbs = _dbsvc.list_dbs(True)
    except _http.psycopg2.OperationalError:
        dbs = []
    if dbs:  # an empty answer means the database server failed: do not keep it
        _db_list_cache.update(at=now, dbs=dbs)
    return _http.db_filter(dbs, host)


_http.db_list = _cached_db_list
