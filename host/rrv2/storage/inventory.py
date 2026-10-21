"""Certified scalar inventories with resumable primary-key initialization."""
from .codec import decode, encode

ACTIVE = "('staging','verifying','verified','cancelled','duplicate')"


class Inventory:
    VERSION = 1

    def __init__(self, store, scope, *, fresh=False):
        self.store, self.db, self.scope = store, store.db, scope
        self.table = scope + "_inventory"
        self.names = (("page", "checkpoint", "descriptor", "jobs", "refs", "bundles", "roots", "locks")
                      if scope == "historical" else ("attempts", "edges"))
        fields = ",".join(name + " INTEGER NOT NULL DEFAULT 0,p_" + name + " INTEGER NOT NULL DEFAULT 0"
                          for name in self.names)
        store.footprint.spend(2, scope + " certificate initialization and version probe")
        self.db.execute(f"CREATE TABLE IF NOT EXISTS {self.table} (id INTEGER PRIMARY KEY CHECK(id=1),"
                        "version INTEGER NOT NULL,ready INTEGER NOT NULL,dirty INTEGER NOT NULL,"
                        "phase INTEGER NOT NULL,cursor BLOB NOT NULL,generation INTEGER NOT NULL," + fields + ")")
        with self.db:
            self.db.execute(f"INSERT OR IGNORE INTO {self.table} (id,version,ready,dirty,phase,cursor,generation) "
                            "VALUES (1,?,?,0,0,?,1)", (self.VERSION, int(fresh), encode(None)))
            self.db.execute(f"UPDATE {self.table} SET ready=0,dirty=1,version=? WHERE version!=?",
                            (self.VERSION, self.VERSION))
        if scope == "historical":
            self._historical_triggers()
        else:
            self.db.execute("CREATE TABLE IF NOT EXISTS shared_edge_counts "
                            "(attempt TEXT PRIMARY KEY,generation INTEGER NOT NULL,edges INTEGER NOT NULL)")
            self._shared_triggers()

    def _update(self, changes):
        return (f"UPDATE {self.table} SET dirty=CASE WHEN ready=0 THEN 1 ELSE dirty END," +
                ",".join(f"{name}={name}+CASE WHEN ready=1 THEN ({delta}) ELSE 0 END"
                         for name, delta in changes.items()) + " WHERE id=1;")

    def _trigger(self, name, event, table, body, condition=""):
        self.db.execute(f"CREATE TRIGGER IF NOT EXISTS {name} AFTER {event} ON {table} "
                        f"{condition} BEGIN {body} END")

    def _historical_triggers(self):
        for event, row, sign in (("INSERT", "NEW", "+"), ("DELETE", "OLD", "-")):
            suffix = event.lower()
            self._trigger("inventory_file_" + suffix, event, "historical_files", self._update({
                kind: sign + f"({row}.kind='{kind}')" for kind in ("page", "checkpoint", "descriptor")}))
            self._trigger("inventory_job_" + suffix, event, "historical_jobs",
                          self._update({"jobs": sign + f"({row}.state IN {ACTIVE})"}))
            self._trigger("inventory_page_" + suffix, event, "historical_pages",
                          self._update({"refs": sign + f"EXISTS(SELECT 1 FROM historical_jobs "
                                       f"WHERE id={row}.owner AND state IN {ACTIVE})"}))
            for singular, table in (("bundles", "historical_bundles"), ("roots", "historical_roots"),
                                    ("locks", "historical_locks")):
                self._trigger("inventory_" + singular + "_" + suffix, event, table,
                              self._update({singular: sign + "1"}))
        self._trigger("inventory_job_state", "UPDATE OF state", "historical_jobs", self._update({
            "jobs": f"(NEW.state IN {ACTIVE})-(OLD.state IN {ACTIVE})",
            "refs": f"CASE WHEN OLD.state IN {ACTIVE} AND NEW.state NOT IN {ACTIVE} THEN -OLD.pages "
                    f"WHEN OLD.state NOT IN {ACTIVE} AND NEW.state IN {ACTIVE} THEN NEW.pages ELSE 0 END"}),
            "WHEN OLD.state!=NEW.state")

    def _shared_triggers(self):
        for event, row, sign in (("INSERT", "NEW", "+"), ("DELETE", "OLD", "-")):
            suffix = event.lower()
            body = self._update({"attempts": sign + "1"})
            body += (f"INSERT INTO shared_edge_counts SELECT NEW.id,generation,0 FROM {self.table} WHERE id=1;"
                     if event == "INSERT" else "DELETE FROM shared_edge_counts WHERE attempt=OLD.id;")
            self._trigger("inventory_attempt_" + suffix, event, "shared_attempts", body)
            body = self._update({"edges": sign + "1"})
            body += (f"UPDATE shared_edge_counts SET edges=edges{sign}1 WHERE attempt={row}.attempt "
                     f"AND generation=(SELECT generation FROM {self.table} WHERE id=1 AND ready=1);")
            self._trigger("inventory_edge_" + suffix, event, "shared_attempt_edges", body)

    def totals(self):
        self.store.footprint.spend(1, self.scope + " certified totals")
        row = self.db.execute(f"SELECT ready,{','.join(self.names)} FROM {self.table} WHERE id=1").fetchone()
        if not row[0]:
            raise OverflowError(self.scope + " inventory requires certification")
        return dict(zip(self.names, row[1:]))

    def edge_count(self, attempt):
        self.store.footprint.spend(1, "certified attempt edges")
        row = self.db.execute("SELECT c.edges FROM shared_edge_counts c JOIN shared_inventory i "
                              "ON i.id=1 AND i.ready=1 AND c.generation=i.generation WHERE c.attempt=?",
                              (attempt,)).fetchone()
        if row is None:
            raise OverflowError("shared edge inventory requires certification")
        return row[0]

    def step(self, limit=8):
        """Run before reclamation; partial totals never authorize allocation."""
        account, budget = self.store.footprint, self.store.budget
        if budget is None:
            raise ValueError("inventory certification requires a request budget")
        account.spend(1, self.scope + " certificate")
        state = self.db.execute(f"SELECT ready,dirty,phase,cursor,generation FROM {self.table} WHERE id=1").fetchone()
        if state[0]:
            return False
        with self.db:
            if state[1]:
                account.spend(1, "restart dirty inventory")
                self.db.execute(f"UPDATE {self.table} SET dirty=0,phase=0,cursor=?,generation=generation+1," +
                                ",".join("p_" + name + "=0" for name in self.names) + " WHERE id=1", (encode(None),))
                state = (0, 0, 0, encode(None), state[4] + 1)
            phase, cursor, generation = state[2], decode(state[3]), state[4]
            phases = (("historical_files", "hash", "kind"), ("historical_jobs", "id", "state"),
                      ("historical_pages", "owner,slot", "owner"), ("historical_bundles", "digest", "digest"),
                      ("historical_roots", "token", "token"), ("historical_locks", "digest", "digest")) if self.scope == "historical" else (
                      ("shared_attempts", "id", "id"), ("shared_attempt_edges", "attempt,slot", "attempt"))
            units = 0
            while phase < len(phases) and units < limit and budget.remaining >= 5:
                table, keys, data = phases[phase]
                columns = keys + "," + data
                where, args = ("", ()) if cursor is None else (
                    " WHERE (" + keys + ")>(" + ",".join("?" for _ in keys.split(",")) + ")", tuple(cursor))
                account.spend(4, "inventory row, join, partial totals and cursor")
                row = self.db.execute(f"SELECT {columns} FROM {table}{where} ORDER BY {keys} LIMIT 1", args).fetchone()
                units += 1
                if row is None:
                    phase, cursor = phase + 1, None
                    self.db.execute(f"UPDATE {self.table} SET phase=?,cursor=? WHERE id=1", (phase, encode(None)))
                    continue
                key_count = len(keys.split(","))
                cursor, value = row[:key_count], row[key_count]
                delta = {}
                if self.scope == "historical":
                    if phase == 0:
                        delta[value] = 1
                    elif phase == 1:
                        delta["jobs"] = int(value in ("staging", "verifying", "verified", "cancelled", "duplicate"))
                    elif phase == 2:
                        job = self.db.execute("SELECT state FROM historical_jobs WHERE id=?", (value,)).fetchone()
                        delta["refs"] = int(job is not None and job[0] in ("staging", "verifying", "verified", "cancelled", "duplicate"))
                    else:
                        delta[("bundles", "roots", "locks")[phase - 3]] = 1
                elif phase == 0:
                    delta["attempts"] = 1
                    self.db.execute("INSERT INTO shared_edge_counts VALUES (?,?,0) ON CONFLICT(attempt) "
                                    "DO UPDATE SET generation=excluded.generation,edges=0", (value, generation))
                else:
                    delta["edges"] = 1
                    self.db.execute("UPDATE shared_edge_counts SET edges=edges+1 WHERE attempt=? AND generation=?",
                                    (value, generation))
                updates = ["p_" + name + "=p_" + name + "+?" for name in delta]
                self.db.execute(f"UPDATE {self.table} SET " + ",".join(updates + ["cursor=?"]) + " WHERE id=1",
                                (*delta.values(), encode(cursor)))
            if phase == len(phases) and budget.remaining >= 3:
                account.spend(2, "certify completed inventory")
                self.db.execute(f"UPDATE {self.table} SET ready=1," + ",".join(name + "=p_" + name for name in self.names) +
                                " WHERE id=1 AND dirty=0 AND version=?", (self.VERSION,))
        return True
