

import sqlite3
import csv
import os
import json
import shutil
from tkinter import ttk, messagebox, filedialog
import tkinter as tk
import customtkinter as ctk
from datetime import datetime, timedelta

# ── Palette ──────────────────────────────────────────────────────────────────
COLOR_BG_DARK       = "#121212"
COLOR_BG_LIGHT      = "#F4F5F7"
COLOR_SURFACE_DARK  = "#1A1A1A"
COLOR_SURFACE_LIGHT = "#FFFFFF"
COLOR_CARD_DARK     = "#222222"
COLOR_CARD_LIGHT    = "#EBEFF2"
COLOR_ACCENT_GOLD   = "#D4AF37"
COLOR_TEXT_DARK     = "#FFFFFF"
COLOR_TEXT_LIGHT    = "#1C1C1E"
COLOR_MUTED_DARK    = "#8E8E93"
COLOR_MUTED_LIGHT   = "#636366"
COLOR_BORDER_DARK   = "#2C2C2C"
COLOR_BORDER_LIGHT  = "#D1D1D6"
COLOR_DANGER        = "#E74C3C"
COLOR_SUCCESS       = "#2ECC71"
COLOR_WARN          = "#F39C12"

ALL_ROOM_STATUSES = ("Available", "Occupied", "Maintenance", "Needs Cleaning")
PRIORITY_LEVELS   = ("Low", "Medium", "High", "Critical")
PRIORITY_COLORS   = {"Low": COLOR_SUCCESS, "Medium": COLOR_WARN,
                     "High": "#E67E22", "Critical": COLOR_DANGER}

STATE_FILE = "hotel_window_state.json"


# ── Sortable treeview ─────────────────────────────────────────────────────────

def make_sortable(tree, columns):
    sort_state = {col: False for col in columns}

    def sort_by(col):
        reverse = sort_state[col]
        data = [(tree.set(child, col), child) for child in tree.get_children("")]
        try:
            data.sort(key=lambda t: float(t[0].replace("NGN", "").replace(",", "").strip()),
                      reverse=reverse)
        except ValueError:
            data.sort(key=lambda t: t[0].lower(), reverse=reverse)
        for i, (_, child) in enumerate(data):
            tree.move(child, "", i)
        sort_state[col] = not reverse
        arrow = "  ▲" if not reverse else "  ▼"
        for c in columns:
            tree.heading(c, text=c.upper() + (arrow if c == col else ""))

    try:
        for col in columns:
            tree.heading(col, command=lambda c=col: sort_by(c))
    except Exception:
        pass


# ── CSV export ────────────────────────────────────────────────────────────────

def export_tree_to_csv(tree, columns, default_name="export.csv"):
    path = filedialog.asksaveasfilename(
        defaultextension=".csv",
        filetypes=[("CSV files", "*.csv")],
        initialfile=default_name)
    if not path:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row_id in tree.get_children():
            writer.writerow(tree.item(row_id)["values"])
    messagebox.showinfo("Export Complete", f"Data exported to:\n{path}")


# ── Right-click context menu ──────────────────────────────────────────────────

def attach_context_menu(tree, menu_items):
    menu = tk.Menu(tree, tearoff=0)
    for label, cmd in menu_items:
        if label == "---":
            menu.add_separator()
        else:
            menu.add_command(label=label, command=lambda c=cmd: c())

    def on_right_click(event):
        iid = tree.identify_row(event.y)
        if iid:
            tree.selection_set(iid)
            menu.post(event.x_root, event.y_root)

    tree.bind("<Button-3>", on_right_click)
    return menu


# ── Database Manager ──────────────────────────────────────────────────────────

class DatabaseManager:
    def __init__(self, db_name="hotel_enterprise.db"):
        self.db_name = db_name
        self.init_db()

    def _conn(self):
        conn = sqlite3.connect(self.db_name)
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_db(self):
        with self._conn() as c:
            cur = c.cursor()

            # system_users
            cur.execute("""CREATE TABLE IF NOT EXISTS system_users(
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'admin')""")
            try:
                cur.execute("ALTER TABLE system_users ADD COLUMN role TEXT NOT NULL DEFAULT 'admin'")
            except Exception:
                pass

            # activity logs
            cur.execute("""CREATE TABLE IF NOT EXISTS system_activity_logs(
                log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL, operator TEXT NOT NULL,
                action TEXT NOT NULL, details TEXT)""")

            # rooms
            cur.execute("""CREATE TABLE IF NOT EXISTS rooms(
                room_number TEXT PRIMARY KEY, room_type TEXT NOT NULL,
                price REAL NOT NULL, status TEXT NOT NULL,
                notes TEXT DEFAULT '')""")
            row = cur.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='rooms'"
            ).fetchone()
            if row and "Needs Cleaning" not in row[0] and "CHECK" in row[0]:
                try:
                    cur.execute("ALTER TABLE rooms RENAME TO _rooms_old")
                    cur.execute("""CREATE TABLE rooms(
                        room_number TEXT PRIMARY KEY, room_type TEXT NOT NULL,
                        price REAL NOT NULL, status TEXT NOT NULL,
                        notes TEXT DEFAULT '')""")
                    cur.execute("INSERT INTO rooms SELECT *, '' FROM _rooms_old")
                    cur.execute("DROP TABLE _rooms_old")
                except Exception:
                    pass
            # add notes column if missing
            try:
                cur.execute("ALTER TABLE rooms ADD COLUMN notes TEXT DEFAULT ''")
            except Exception:
                pass

            # room_rate_history
            cur.execute("""CREATE TABLE IF NOT EXISTS room_rate_history(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_number TEXT NOT NULL,
                old_price REAL NOT NULL,
                new_price REAL NOT NULL,
                changed_at TEXT NOT NULL,
                changed_by TEXT NOT NULL)""")

            # room_blocks
            cur.execute("""CREATE TABLE IF NOT EXISTS room_blocks(
                block_id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_number TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                reason TEXT NOT NULL,
                blocked_by TEXT NOT NULL)""")

            # guests
            cur.execute("""CREATE TABLE IF NOT EXISTS guests(
                guest_id INTEGER PRIMARY KEY AUTOINCREMENT,
                first_name TEXT NOT NULL, last_name TEXT NOT NULL,
                phone TEXT NOT NULL, email TEXT,
                notes TEXT DEFAULT '',
                blacklisted INTEGER DEFAULT 0,
                blacklist_reason TEXT DEFAULT '')""")
            for col in ["notes TEXT DEFAULT ''",
                        "blacklisted INTEGER DEFAULT 0",
                        "blacklist_reason TEXT DEFAULT ''"]:
                try:
                    cur.execute(f"ALTER TABLE guests ADD COLUMN {col}")
                except Exception:
                    pass

            # reservations
            cur.execute("""CREATE TABLE IF NOT EXISTS reservations(
                reservation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guest_id INTEGER NOT NULL, room_number TEXT NOT NULL,
                check_in TEXT NOT NULL, check_out TEXT NOT NULL,
                status TEXT NOT NULL,
                deposit_collected INTEGER DEFAULT 0,
                FOREIGN KEY(guest_id) REFERENCES guests(guest_id) ON DELETE CASCADE,
                FOREIGN KEY(room_number) REFERENCES rooms(room_number) ON DELETE CASCADE)""")
            try:
                cur.execute("ALTER TABLE reservations ADD COLUMN deposit_collected INTEGER DEFAULT 0")
            except Exception:
                pass

            # payments
            cur.execute("""CREATE TABLE IF NOT EXISTS payments(
                payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guest_id INTEGER NOT NULL, amount REAL NOT NULL,
                method TEXT NOT NULL, payment_date TEXT NOT NULL,
                FOREIGN KEY(guest_id) REFERENCES guests(guest_id) ON DELETE CASCADE)""")

            # maintenance_requests
            cur.execute("""CREATE TABLE IF NOT EXISTS maintenance_requests(
                request_id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_number TEXT NOT NULL,
                reason TEXT NOT NULL,
                reported_at TEXT NOT NULL,
                reported_by TEXT NOT NULL,
                expected_fix TEXT,
                is_resolved INTEGER NOT NULL DEFAULT 0,
                priority TEXT DEFAULT 'Medium',
                resolution_note TEXT DEFAULT '')""")
            for col in ["priority TEXT DEFAULT 'Medium'",
                        "resolution_note TEXT DEFAULT ''"]:
                try:
                    cur.execute(f"ALTER TABLE maintenance_requests ADD COLUMN {col}")
                except Exception:
                    pass

            # system_settings
            cur.execute("""CREATE TABLE IF NOT EXISTS system_settings(
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL)""")

            # failed_login_attempts
            cur.execute("""CREATE TABLE IF NOT EXISTS failed_login_attempts(
                username TEXT PRIMARY KEY,
                attempt_count INTEGER DEFAULT 0,
                lockout_until TEXT DEFAULT '')""")

            # night_audit_saved_dates
            cur.execute("""CREATE TABLE IF NOT EXISTS night_audit_saved_dates(
                audit_date TEXT PRIMARY KEY)""")

            # guest_extras — itemised charges (food, parking, maintenance, etc.)
            cur.execute("""CREATE TABLE IF NOT EXISTS guest_extras(
                extra_id INTEGER PRIMARY KEY AUTOINCREMENT,
                guest_id INTEGER NOT NULL,
                reservation_id INTEGER,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                added_by TEXT NOT NULL,
                added_at TEXT NOT NULL,
                FOREIGN KEY(guest_id) REFERENCES guests(guest_id) ON DELETE CASCADE)""")

            c.commit()
        self.seed_initial_data()

    def seed_initial_data(self):
        with self._conn() as c:
            cur = c.cursor()
            cur.execute("SELECT COUNT(*) FROM system_users")
            if cur.fetchone()[0] == 0:
                cur.execute("INSERT INTO system_users VALUES (?,?,?)",
                            ("admin", "admin123", "admin"))
            # default settings
            defaults = [
                ("hotel_name", "Edlivky Hotel"),
                ("auto_refresh_minutes", "5"),
                ("session_timeout_minutes", "30"),
                ("font_size", "Medium"),
            ]
            for k, v in defaults:
                cur.execute("INSERT OR IGNORE INTO system_settings VALUES(?,?)", (k, v))
            c.commit()

    # ── Settings ──────────────────────────────────────────────────────────────

    def get_setting(self, key, default=""):
        with self._conn() as c:
            row = c.cursor().execute(
                "SELECT value FROM system_settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else default

    def set_setting(self, key, value):
        with self._conn() as c:
            c.cursor().execute(
                "INSERT OR REPLACE INTO system_settings(key,value) VALUES(?,?)", (key, value))
            c.commit()

    # ── Logging ───────────────────────────────────────────────────────────────

    def log_activity(self, operator, action, details):
        try:
            with self._conn() as c:
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                c.cursor().execute(
                    "INSERT INTO system_activity_logs(timestamp,operator,action,details) VALUES(?,?,?,?)",
                    (ts, operator, action, details))
                c.commit()
        except Exception:
            pass

    # ── Auth / Users ──────────────────────────────────────────────────────────

    def is_locked_out(self, username):
        with self._conn() as c:
            row = c.cursor().execute(
                "SELECT lockout_until FROM failed_login_attempts WHERE username=?",
                (username,)).fetchone()
            if row and row[0]:
                try:
                    until = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")
                    if datetime.now() < until:
                        remaining = int((until - datetime.now()).total_seconds() / 60) + 1
                        return True, remaining
                except Exception:
                    pass
            return False, 0

    def record_failed_login(self, username):
        with self._conn() as c:
            cur = c.cursor()
            row = cur.execute(
                "SELECT attempt_count FROM failed_login_attempts WHERE username=?",
                (username,)).fetchone()
            count = (row[0] + 1) if row else 1
            lockout = ""
            if count >= 5:
                lockout = (datetime.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
                count = 0
            cur.execute(
                "INSERT OR REPLACE INTO failed_login_attempts(username,attempt_count,lockout_until) VALUES(?,?,?)",
                (username, count, lockout))
            c.commit()
            return count, lockout != ""

    def clear_failed_logins(self, username):
        with self._conn() as c:
            c.cursor().execute(
                "DELETE FROM failed_login_attempts WHERE username=?", (username,))
            c.commit()

    def verify_credentials(self, username, password):
        with self._conn() as c:
            row = c.cursor().execute(
                "SELECT * FROM system_users WHERE username=? AND password_hash=?",
                (username, password)).fetchone()
            return row is not None

    def get_user_role(self, username):
        with self._conn() as c:
            row = c.cursor().execute(
                "SELECT role FROM system_users WHERE username=?", (username,)).fetchone()
            return row[0] if row else "receptionist"

    def get_users(self):
        with self._conn() as c:
            return c.cursor().execute(
                "SELECT username, role FROM system_users ORDER BY username").fetchall()

    def add_user(self, username, password, role):
        try:
            with self._conn() as c:
                c.cursor().execute("INSERT INTO system_users VALUES(?,?,?)",
                                   (username, password, role))
                c.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def delete_user(self, username):
        try:
            with self._conn() as c:
                c.cursor().execute("DELETE FROM system_users WHERE username=?", (username,))
                c.commit()
            return True
        except Exception:
            return False

    def update_password(self, username, new_password):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "UPDATE system_users SET password_hash=? WHERE username=?",
                    (new_password, username))
                c.commit()
            return True
        except Exception:
            return False

    def update_user_role(self, username, role):
        try:
            with self._conn() as c:
                c.cursor().execute("UPDATE system_users SET role=? WHERE username=?",
                                   (role, username))
                c.commit()
            return True
        except Exception:
            return False

    # ── Dashboard ─────────────────────────────────────────────────────────────

    def get_dashboard_stats(self):
        with self._conn() as c:
            cur = c.cursor()
            occ   = cur.execute("SELECT COUNT(*) FROM rooms WHERE status='Occupied'").fetchone()[0]
            avail = cur.execute("SELECT COUNT(*) FROM rooms WHERE status='Available'").fetchone()[0]
            res   = cur.execute("SELECT COUNT(*) FROM reservations WHERE status='Active'").fetchone()[0]
            rev   = cur.execute("SELECT SUM(amount) FROM payments").fetchone()[0] or 0.0
            clean = cur.execute("SELECT COUNT(*) FROM rooms WHERE status='Needs Cleaning'").fetchone()[0]
            # This month / last month revenue
            now = datetime.now()
            this_m = now.strftime("%Y-%m")
            if now.month == 1:
                last_m = f"{now.year-1}-12"
            else:
                last_m = f"{now.year}-{now.month-1:02d}"
            rev_this = cur.execute(
                "SELECT SUM(amount) FROM payments WHERE payment_date LIKE ?",
                (this_m + "%",)).fetchone()[0] or 0.0
            rev_last = cur.execute(
                "SELECT SUM(amount) FROM payments WHERE payment_date LIKE ?",
                (last_m + "%",)).fetchone()[0] or 0.0
            return occ, avail, res, rev, clean, rev_this, rev_last

    def get_upcoming_arrivals(self, days=7):
        today = datetime.now().strftime("%Y-%m-%d")
        future = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")
        with self._conn() as c:
            return c.cursor().execute("""
                SELECT g.first_name||' '||g.last_name, r.room_number,
                       r.check_in, r.check_out
                FROM reservations r JOIN guests g ON r.guest_id=g.guest_id
                WHERE r.check_in >= ? AND r.check_in <= ?
                  AND r.status='Active'
                ORDER BY r.check_in""", (today, future)).fetchall()

    def get_occupancy_history(self, days=7):
        results = []
        with self._conn() as c:
            cur = c.cursor()
            total = cur.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] or 1
            for i in range(days - 1, -1, -1):
                d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
                cnt = cur.execute(
                    "SELECT COUNT(*) FROM reservations WHERE status='Active' AND check_in<=? AND check_out>?",
                    (d, d)).fetchone()[0]
                results.append((d[-5:], cnt, total))
        return results

    def get_occupancy_history_30(self):
        results = []
        with self._conn() as c:
            cur = c.cursor()
            total = cur.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] or 1
            for i in range(29, -1, -1):
                d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
                cnt = cur.execute(
                    "SELECT COUNT(*) FROM reservations WHERE status='Active' AND check_in<=? AND check_out>?",
                    (d, d)).fetchone()[0]
                pct = round(cnt / total * 100) if total else 0
                results.append((d[-5:], pct))
        return results

    # ── Rooms ─────────────────────────────────────────────────────────────────

    def get_rooms(self, filter_status="All"):
        with self._conn() as c:
            if filter_status == "All":
                return c.cursor().execute(
                    "SELECT room_number, room_type, price, status, notes FROM rooms ORDER BY CAST(room_number AS INTEGER), room_number"
                ).fetchall()
            return c.cursor().execute(
                "SELECT room_number, room_type, price, status, notes FROM rooms WHERE status=? ORDER BY CAST(room_number AS INTEGER), room_number",
                (filter_status,)).fetchall()

    def add_room(self, num, rtype, price, status, notes=""):
        try:
            with self._conn() as c:
                c.cursor().execute("INSERT INTO rooms(room_number,room_type,price,status,notes) VALUES(?,?,?,?,?)",
                                   (num, rtype, price, status, notes))
                c.commit()
            return True, ""
        except sqlite3.IntegrityError:
            return False, "Room number already exists."

    def update_room(self, room_number, rtype, price, status, notes="", changed_by=None):
        try:
            with self._conn() as c:
                cur = c.cursor()
                # check if price changed for history
                if changed_by:
                    old = cur.execute("SELECT price FROM rooms WHERE room_number=?", (room_number,)).fetchone()
                    if old and old[0] != price:
                        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        cur.execute(
                            "INSERT INTO room_rate_history(room_number,old_price,new_price,changed_at,changed_by) VALUES(?,?,?,?,?)",
                            (room_number, old[0], price, ts, changed_by))
                cur.execute(
                    "UPDATE rooms SET room_type=?,price=?,status=?,notes=? WHERE room_number=?",
                    (rtype, price, status, notes, room_number))
                c.commit()
            return True
        except Exception:
            return False

    def delete_room(self, room_number):
        try:
            with self._conn() as c:
                c.cursor().execute("DELETE FROM rooms WHERE room_number=?", (room_number,))
                c.commit()
            return True
        except Exception:
            return False

    def mark_room_clean(self, room_number):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "UPDATE rooms SET status='Available' WHERE room_number=? AND status='Needs Cleaning'",
                    (room_number,))
                c.commit()
            return True
        except Exception:
            return False

    def update_room_status_bulk(self, room_numbers, new_status):
        try:
            with self._conn() as c:
                cur = c.cursor()
                for rn in room_numbers:
                    cur.execute("UPDATE rooms SET status=? WHERE room_number=?", (new_status, rn))
                c.commit()
            return True
        except Exception:
            return False

    def get_rate_history(self, room_number):
        with self._conn() as c:
            return c.cursor().execute(
                "SELECT old_price, new_price, changed_at, changed_by FROM room_rate_history WHERE room_number=? ORDER BY changed_at DESC",
                (room_number,)).fetchall()

    # ── Room Blocks ───────────────────────────────────────────────────────────

    def add_room_block(self, room_number, start_date, end_date, reason, blocked_by):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "INSERT INTO room_blocks(room_number,start_date,end_date,reason,blocked_by) VALUES(?,?,?,?,?)",
                    (room_number, start_date, end_date, reason, blocked_by))
                c.commit()
            return True
        except Exception:
            return False

    def get_room_blocks(self, room_number=None):
        with self._conn() as c:
            if room_number:
                return c.cursor().execute(
                    "SELECT block_id,room_number,start_date,end_date,reason,blocked_by FROM room_blocks WHERE room_number=? ORDER BY start_date DESC",
                    (room_number,)).fetchall()
            return c.cursor().execute(
                "SELECT block_id,room_number,start_date,end_date,reason,blocked_by FROM room_blocks ORDER BY start_date DESC").fetchall()

    def delete_room_block(self, block_id):
        try:
            with self._conn() as c:
                c.cursor().execute("DELETE FROM room_blocks WHERE block_id=?", (block_id,))
                c.commit()
            return True
        except Exception:
            return False

    def is_room_blocked(self, room_number, check_in, check_out):
        with self._conn() as c:
            cnt = c.cursor().execute(
                """SELECT COUNT(*) FROM room_blocks
                   WHERE room_number=? AND start_date < ? AND end_date > ?""",
                (room_number, check_out, check_in)).fetchone()[0]
            return cnt > 0

    # ── Maintenance Requests ──────────────────────────────────────────────────

    def add_maintenance_request(self, room_number, reason, expected_fix, reported_by, priority="Medium"):
        try:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M")
            with self._conn() as c:
                c.cursor().execute(
                    "INSERT INTO maintenance_requests(room_number,reason,reported_at,reported_by,expected_fix,priority) VALUES(?,?,?,?,?,?)",
                    (room_number, reason, ts, reported_by, expected_fix, priority))
                c.commit()
            return True
        except Exception:
            return False

    def get_maintenance_requests(self, open_only=True):
        with self._conn() as c:
            q = """SELECT request_id,room_number,reason,reported_at,reported_by,
                          expected_fix,is_resolved,priority FROM maintenance_requests"""
            if open_only:
                q += " WHERE is_resolved=0"
            q += " ORDER BY CASE priority WHEN 'Critical' THEN 0 WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END, reported_at DESC"
            return c.cursor().execute(q).fetchall()

    def resolve_maintenance_request(self, request_id, resolution_note=""):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "UPDATE maintenance_requests SET is_resolved=1, resolution_note=? WHERE request_id=?",
                    (resolution_note, request_id))
                c.commit()
            return True
        except Exception:
            return False

    # ── Guests ────────────────────────────────────────────────────────────────

    def get_guests(self):
        with self._conn() as c:
            return c.cursor().execute("""
                SELECT g.guest_id, g.first_name, g.last_name, g.phone, g.email,
                       COUNT(r.reservation_id) as visit_count,
                       g.blacklisted, g.notes
                FROM guests g
                LEFT JOIN reservations r ON g.guest_id=r.guest_id
                GROUP BY g.guest_id
                ORDER BY g.last_name, g.first_name""").fetchall()

    def add_guest(self, first, last, phone, email, notes=""):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "INSERT INTO guests(first_name,last_name,phone,email,notes) VALUES(?,?,?,?,?)",
                    (first, last, phone, email, notes))
                c.commit()
            return True, ""
        except Exception:
            return False, "Could not save guest."

    def update_guest(self, guest_id, first, last, phone, email, notes=""):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "UPDATE guests SET first_name=?,last_name=?,phone=?,email=?,notes=? WHERE guest_id=?",
                    (first, last, phone, email, notes, guest_id))
                c.commit()
            return True
        except Exception:
            return False

    def set_guest_blacklist(self, guest_id, blacklisted, reason=""):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "UPDATE guests SET blacklisted=?, blacklist_reason=? WHERE guest_id=?",
                    (1 if blacklisted else 0, reason, guest_id))
                c.commit()
            return True
        except Exception:
            return False

    def get_guest_blacklist_status(self, guest_id):
        with self._conn() as c:
            row = c.cursor().execute(
                "SELECT blacklisted, blacklist_reason FROM guests WHERE guest_id=?",
                (guest_id,)).fetchone()
            return (row[0], row[1]) if row else (0, "")

    def delete_guest(self, guest_id):
        try:
            with self._conn() as c:
                c.cursor().execute("DELETE FROM guests WHERE guest_id=?", (guest_id,))
                c.commit()
            return True
        except Exception:
            return False

    def get_guest_receipt(self, guest_id):
        with self._conn() as c:
            cur = c.cursor()
            guest = cur.execute(
                "SELECT first_name,last_name,phone,email FROM guests WHERE guest_id=?",
                (guest_id,)).fetchone()
            reservations = cur.execute(
                "SELECT room_number,check_in,check_out,status FROM reservations WHERE guest_id=?",
                (guest_id,)).fetchall()
            payments = cur.execute(
                "SELECT amount,method,payment_date FROM payments WHERE guest_id=?",
                (guest_id,)).fetchall()
            return guest, reservations, payments

    def get_guest_history(self, guest_id):
        with self._conn() as c:
            cur = c.cursor()
            guest = cur.execute(
                "SELECT first_name,last_name,phone,email FROM guests WHERE guest_id=?",
                (guest_id,)).fetchone()
            stays = cur.execute(
                """SELECT r.room_number, rm.room_type, r.check_in, r.check_out,
                          r.status, rm.price
                   FROM reservations r
                   LEFT JOIN rooms rm ON r.room_number=rm.room_number
                   WHERE r.guest_id=?
                   ORDER BY r.check_in DESC""", (guest_id,)).fetchall()
            payments = cur.execute(
                "SELECT SUM(amount) FROM payments WHERE guest_id=?", (guest_id,)).fetchone()
            total_paid = payments[0] or 0.0
            return guest, stays, total_paid

    # ── Extra Charges (Stay Billing) ──────────────────────────────────────────

    def add_extra_charge(self, guest_id, reservation_id, category, description, amount, added_by):
        try:
            date_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            with self._conn() as c:
                c.cursor().execute(
                    "INSERT INTO guest_extras(guest_id,reservation_id,category,description,amount,added_by,added_at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (guest_id, reservation_id, category, description, amount, added_by, date_str))
                c.commit()
            return True
        except Exception:
            return False

    def get_extra_charges(self, guest_id, reservation_id=None):
        with self._conn() as c:
            if reservation_id:
                return c.cursor().execute(
                    "SELECT extra_id,category,description,amount,added_by,added_at"
                    " FROM guest_extras WHERE guest_id=? AND reservation_id=?"
                    " ORDER BY added_at", (guest_id, reservation_id)).fetchall()
            return c.cursor().execute(
                "SELECT extra_id,category,description,amount,added_by,added_at"
                " FROM guest_extras WHERE guest_id=?"
                " ORDER BY added_at", (guest_id,)).fetchall()

    def delete_extra_charge(self, extra_id):
        try:
            with self._conn() as c:
                c.cursor().execute("DELETE FROM guest_extras WHERE extra_id=?", (extra_id,))
                c.commit()
            return True
        except Exception:
            return False

    def get_guest_active_reservations(self, guest_id):
        with self._conn() as c:
            return c.cursor().execute(
                """SELECT r.reservation_id, r.room_number, rm.room_type, rm.price,
                          r.check_in, r.check_out, r.status
                   FROM reservations r
                   LEFT JOIN rooms rm ON r.room_number=rm.room_number
                   WHERE r.guest_id=?
                   ORDER BY r.check_in DESC LIMIT 20""",
                (guest_id,)).fetchall()

    # ── Reservations ──────────────────────────────────────────────────────────

    def get_reservations(self):
        with self._conn() as c:
            return c.cursor().execute("""
                SELECT r.reservation_id, g.first_name||' '||g.last_name,
                       r.room_number, r.check_in, r.check_out, r.status,
                       r.deposit_collected
                FROM reservations r JOIN guests g ON r.guest_id=g.guest_id
                ORDER BY r.check_in DESC""").fetchall()

    def get_reservations_for_calendar(self, year, month):
        with self._conn() as c:
            prefix = f"{year:04d}-{month:02d}"
            return c.cursor().execute("""
                SELECT r.room_number, r.check_in, r.check_out, r.status,
                       g.first_name||' '||g.last_name
                FROM reservations r JOIN guests g ON r.guest_id=g.guest_id
                WHERE (r.check_in LIKE ? OR r.check_out LIKE ? OR
                       (r.check_in < ? AND r.check_out > ?))
                  AND r.status IN ('Active','Checked Out')""",
                (prefix + "%", prefix + "%",
                 f"{year:04d}-{month:02d}-01",
                 f"{year:04d}-{month:02d}-31")).fetchall()

    def check_booking_conflict(self, room_number, check_in, check_out, exclude_id=None):
        with self._conn() as c:
            q = """SELECT COUNT(*) FROM reservations
                   WHERE room_number=? AND status='Active'
                   AND check_in < ? AND check_out > ?"""
            args = [room_number, check_out, check_in]
            if exclude_id:
                q += " AND reservation_id != ?"
                args.append(exclude_id)
            return c.cursor().execute(q, args).fetchone()[0] > 0

    def add_reservation(self, guest_id, room_num, check_in, check_out, deposit=0):
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO reservations(guest_id,room_number,check_in,check_out,status,deposit_collected) VALUES(?,?,?,?,'Active',?)",
                (guest_id, room_num, check_in, check_out, deposit))
            res_id = cur.lastrowid
            cur.execute("UPDATE rooms SET status='Occupied' WHERE room_number=?", (room_num,))
            conn.commit()
            return True, res_id
        except Exception:
            conn.rollback()
            return False, None
        finally:
            conn.close()

    def extend_reservation(self, reservation_id, new_check_out):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "UPDATE reservations SET check_out=? WHERE reservation_id=?",
                    (new_check_out, reservation_id))
                c.commit()
            return True
        except Exception:
            return False

    def checkout_reservation(self, reservation_id, room_number):
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE reservations SET status='Checked Out' WHERE reservation_id=?",
                        (reservation_id,))
            cur.execute("UPDATE rooms SET status='Needs Cleaning' WHERE room_number=?",
                        (room_number,))
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            return False
        finally:
            conn.close()

    def cancel_reservation(self, reservation_id, room_number):
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE reservations SET status='Cancelled' WHERE reservation_id=?",
                        (reservation_id,))
            cur.execute("UPDATE rooms SET status='Available' WHERE room_number=?", (room_number,))
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            return False
        finally:
            conn.close()

    def get_reservation_by_id(self, reservation_id):
        with self._conn() as c:
            return c.cursor().execute(
                """SELECT r.reservation_id, g.first_name||' '||g.last_name,
                          r.room_number, r.check_in, r.check_out, r.status
                   FROM reservations r JOIN guests g ON r.guest_id=g.guest_id
                   WHERE r.reservation_id=?""", (reservation_id,)).fetchone()

    # ── Payments ──────────────────────────────────────────────────────────────

    def get_payments(self, from_date=None, to_date=None):
        with self._conn() as c:
            q = """SELECT p.payment_id, g.first_name||' '||g.last_name,
                          p.amount, p.method, p.payment_date, g.guest_id
                   FROM payments p JOIN guests g ON p.guest_id=g.guest_id"""
            args = []
            if from_date and to_date:
                q += " WHERE p.payment_date BETWEEN ? AND ?"
                args = [from_date, to_date + " 23:59:59"]
            q += " ORDER BY p.payment_date DESC"
            return c.cursor().execute(q, args).fetchall()

    def get_payment_method_totals(self, from_date=None, to_date=None):
        with self._conn() as c:
            args = []
            where = ""
            if from_date and to_date:
                where = " WHERE payment_date BETWEEN ? AND ?"
                args = [from_date, to_date + " 23:59:59"]
            rows = c.cursor().execute(
                f"SELECT method, SUM(amount) FROM payments{where} GROUP BY method", args
            ).fetchall()
            return {r[0]: r[1] for r in rows}

    def get_revenue_by_room_type(self):
        with self._conn() as c:
            return c.cursor().execute("""
                SELECT rm.room_type, SUM(p.amount)
                FROM payments p
                JOIN reservations r ON p.guest_id=r.guest_id
                JOIN rooms rm ON r.room_number=rm.room_number
                GROUP BY rm.room_type
                ORDER BY SUM(p.amount) DESC""").fetchall()

    def get_monthly_revenue_report(self, year, month):
        prefix = f"{year:04d}-{month:02d}"
        with self._conn() as c:
            return c.cursor().execute("""
                SELECT p.payment_id, g.first_name||' '||g.last_name,
                       p.amount, p.method, p.payment_date
                FROM payments p JOIN guests g ON p.guest_id=g.guest_id
                WHERE p.payment_date LIKE ?
                ORDER BY p.payment_date""", (prefix + "%",)).fetchall()

    def add_payment(self, guest_id, amount, method):
        try:
            date_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            with self._conn() as c:
                c.cursor().execute(
                    "INSERT INTO payments(guest_id,amount,method,payment_date) VALUES(?,?,?,?)",
                    (guest_id, amount, method, date_str))
                c.commit()
            return True
        except Exception:
            return False

    def delete_payment(self, payment_id):
        try:
            with self._conn() as c:
                c.cursor().execute("DELETE FROM payments WHERE payment_id=?", (payment_id,))
                c.commit()
            return True
        except Exception:
            return False

    # ── Audit ─────────────────────────────────────────────────────────────────

    def get_activity_logs(self):
        with self._conn() as c:
            return c.cursor().execute(
                "SELECT timestamp,operator,action,details FROM system_activity_logs ORDER BY log_id DESC"
            ).fetchall()

    # ── Night Audit ───────────────────────────────────────────────────────────

    def get_night_audit_data(self, date_str):
        with self._conn() as c:
            cur = c.cursor()
            total    = cur.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
            occupied = cur.execute("SELECT COUNT(*) FROM rooms WHERE status='Occupied'").fetchone()[0]
            avail    = cur.execute("SELECT COUNT(*) FROM rooms WHERE status='Available'").fetchone()[0]
            maint    = cur.execute("SELECT COUNT(*) FROM rooms WHERE status='Maintenance'").fetchone()[0]
            cleaning = cur.execute("SELECT COUNT(*) FROM rooms WHERE status='Needs Cleaning'").fetchone()[0]
            checkins = cur.execute(
                "SELECT g.first_name||' '||g.last_name, r.room_number, r.check_in, r.check_out "
                "FROM reservations r JOIN guests g ON r.guest_id=g.guest_id "
                "WHERE r.check_in=? AND r.status='Active'", (date_str,)).fetchall()
            checkouts = cur.execute(
                "SELECT g.first_name||' '||g.last_name, r.room_number, r.check_out "
                "FROM reservations r JOIN guests g ON r.guest_id=g.guest_id "
                "WHERE r.check_out=? AND r.status='Checked Out'", (date_str,)).fetchall()
            payments = cur.execute(
                "SELECT g.first_name||' '||g.last_name, p.amount, p.method, p.payment_date "
                "FROM payments p JOIN guests g ON p.guest_id=g.guest_id "
                "WHERE p.payment_date LIKE ?", (date_str + "%",)).fetchall()
            rev_total = sum(p[1] for p in payments)
            cancels = cur.execute(
                "SELECT g.first_name||' '||g.last_name, r.room_number "
                "FROM reservations r JOIN guests g ON r.guest_id=g.guest_id "
                "WHERE r.check_in=? AND r.status='Cancelled'", (date_str,)).fetchall()
            return {
                "total": total, "occupied": occupied, "available": avail,
                "maintenance": maint, "cleaning": cleaning,
                "checkins": checkins, "checkouts": checkouts,
                "payments": payments, "revenue": rev_total, "cancels": cancels,
            }

    def mark_audit_saved(self, date_str):
        try:
            with self._conn() as c:
                c.cursor().execute(
                    "INSERT OR REPLACE INTO night_audit_saved_dates(audit_date) VALUES(?)",
                    (date_str,))
                c.commit()
        except Exception:
            pass

    def is_audit_saved_today(self):
        today = datetime.now().strftime("%Y-%m-%d")
        with self._conn() as c:
            row = c.cursor().execute(
                "SELECT 1 FROM night_audit_saved_dates WHERE audit_date=?", (today,)).fetchone()
            return row is not None

    # ── Backup / Restore ──────────────────────────────────────────────────────

    def backup_db(self, dest_path):
        try:
            shutil.copy2(self.db_name, dest_path)
            return True
        except Exception:
            return False

    def restore_db(self, src_path):
        try:
            shutil.copy2(src_path, self.db_name)
            return True
        except Exception:
            return False


# ── Main Application ──────────────────────────────────────────────────────────

class HotelSystem(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.db = DatabaseManager()
        self.current_user = None
        self.current_role = None
        self._auto_refresh_job = None
        self._session_timeout_job = None
        self._last_activity = datetime.now()
        self._toast_queue = []
        self._font_scale = {"Small": 0.85, "Medium": 1.0, "Large": 1.2}

        self.title("Edlivky Control Plane  —  V4.7")
        self._load_window_state()
        self.show_login_interface()

        self.bind_all("<Motion>", self._reset_inactivity)
        self.bind_all("<Key>", self._reset_inactivity)
        self.bind_all("<Button>", self._reset_inactivity)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _load_window_state(self):
        try:
            if os.path.exists(STATE_FILE):
                with open(STATE_FILE, "r") as f:
                    s = json.load(f)
                self.geometry(f"{s.get('w',1600)}x{s.get('h',900)}+{s.get('x',100)}+{s.get('y',80)}")
            else:
                self.geometry("1600x900")
            self.minsize(1200, 700)
        except Exception:
            self.geometry("1600x900")
            self.minsize(1200, 700)

    def _save_window_state(self):
        try:
            with open(STATE_FILE, "w") as f:
                json.dump({"w": self.winfo_width(), "h": self.winfo_height(),
                           "x": self.winfo_x(), "y": self.winfo_y()}, f)
        except Exception:
            pass

    def _on_close(self):
        self._save_window_state()
        self.destroy()

    # ── Theme / font helpers ───────────────────────────────────────────────────

    def _is_dark(self):
        return ctk.get_appearance_mode() == "Dark"

    def _colors(self):
        d = self._is_dark()
        return {
            "bg":     COLOR_BG_DARK      if d else COLOR_BG_LIGHT,
            "surf":   COLOR_SURFACE_DARK if d else COLOR_SURFACE_LIGHT,
            "card":   COLOR_CARD_DARK    if d else COLOR_CARD_LIGHT,
            "text":   COLOR_TEXT_DARK    if d else COLOR_TEXT_LIGHT,
            "muted":  COLOR_MUTED_DARK   if d else COLOR_MUTED_LIGHT,
            "border": COLOR_BORDER_DARK  if d else COLOR_BORDER_LIGHT,
        }

    def _is_admin(self):
        return self.current_role == "admin"

    def _font(self, size, weight="normal"):
        fs = self.db.get_setting("font_size", "Medium")
        scale = self._font_scale.get(fs, 1.0)
        return ("Helvetica", max(8, int(size * scale)), weight)

    def _hotel_name(self):
        return self.db.get_setting("hotel_name", "Edlivky Hotel")

    # ── Toast notifications ────────────────────────────────────────────────────

    def toast(self, message, kind="info", duration=3500):
        color = {"info": "#2C2C2C", "success": COLOR_SUCCESS,
                 "warn": COLOR_WARN, "error": COLOR_DANGER}.get(kind, "#2C2C2C")
        t = ctk.CTkToplevel(self)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(fg_color=color)
        lbl = ctk.CTkLabel(t, text=message, font=self._font(12),
                           text_color="white", padx=16, pady=10, wraplength=320)
        lbl.pack()
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        tw = 340; th = 50
        t.geometry(f"{tw}x{th}+{sw - tw - 20}+{sh - th - 60}")
        t.after(duration, t.destroy)

    # ── Inactivity / session timeout ──────────────────────────────────────────

    def _reset_inactivity(self, event=None):
        self._last_activity = datetime.now()

    def _check_session_timeout(self):
        if self.current_user is None:
            return
        try:
            timeout_min = int(self.db.get_setting("session_timeout_minutes", "30"))
        except ValueError:
            timeout_min = 30
        if timeout_min > 0:
            elapsed = (datetime.now() - self._last_activity).total_seconds() / 60
            if elapsed >= timeout_min:
                self.db.log_activity(self.current_user, "Session Timeout",
                                     f"Auto-logged out after {timeout_min} min inactivity.")
                self.current_user = None
                self.current_role = None
                self._cancel_auto_refresh()
                self.show_login_interface()
                return
        self._session_timeout_job = self.after(60000, self._check_session_timeout)

    def _cancel_auto_refresh(self):
        if self._auto_refresh_job:
            self.after_cancel(self._auto_refresh_job)
            self._auto_refresh_job = None

    # ── Night audit reminder check ─────────────────────────────────────────────

    def _check_night_audit_reminder(self):
        if not self.db.is_audit_saved_today():
            now = datetime.now()
            if now.hour >= 22:
                self.toast("⚠ Tonight's night audit report hasn't been saved yet!", "warn", 6000)

    # ── Widget factories ──────────────────────────────────────────────────────

    def _scrolled_tree(self, parent, columns, col_widths=None, multi_select=False):
        col_widths = col_widths or {}
        mode = "extended" if multi_select else "browse"
        tree = ttk.Treeview(parent, columns=columns, show="headings", selectmode=mode)
        for col in columns:
            tree.heading(col, text=col.upper(), anchor="w")
            tree.column(col, anchor="w", width=col_widths.get(col, 150), minwidth=50)
        sb = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True, padx=(15, 0), pady=15)
        sb.pack(side="right", fill="y", padx=(0, 10), pady=15)
        make_sortable(tree, columns)
        return tree

    def _export_btn(self, parent, tree, columns, name):
        C = self._colors()
        ctk.CTkButton(parent, text="Export CSV", width=110, height=34,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=lambda: export_tree_to_csv(tree, columns, name)
                      ).pack(side="right", padx=4)

    def _modal(self, title, w=440, h=460):
        C = self._colors()
        m = ctk.CTkToplevel(self)
        m.title(title)
        m.geometry(f"{w}x{h}")
        m.configure(fg_color=C["surf"])
        m.attributes("-topmost", True)
        m.grab_set()
        return m

    def _field(self, parent, placeholder, show=None, width=340):
        C = self._colors()
        e = ctk.CTkEntry(parent, placeholder_text=placeholder,
                         width=width, fg_color=C["card"], border_color=C["border"],
                         **({"show": show} if show else {}))
        e.pack(pady=8)
        return e

    def _combo(self, parent, values, width=340):
        C = self._colors()
        cb = ctk.CTkComboBox(parent, values=values, width=width,
                             fg_color=C["card"], border_color=C["border"])
        cb.set(values[0])
        cb.pack(pady=8)
        return cb

    def _err_label(self, parent):
        lbl = ctk.CTkLabel(parent, text="", font=self._font(11),
                           text_color=COLOR_DANGER, wraplength=360)
        lbl.pack(pady=(2, 0))
        return lbl

    def _gold_btn(self, parent, text, cmd, width=340):
        ctk.CTkButton(parent, text=text, fg_color=COLOR_ACCENT_GOLD,
                      text_color=COLOR_SURFACE_DARK, hover_color="#B8972F",
                      font=self._font(12, "bold"), width=width,
                      command=cmd).pack(pady=16)

    def _search_row(self, parent, placeholder="Search..."):
        C = self._colors()
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=15, pady=(8, 0))
        ctk.CTkLabel(row, text="Search:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(0, 6))
        sv = tk.StringVar()
        ctk.CTkEntry(row, textvariable=sv, placeholder_text=placeholder,
                     width=270, height=30, fg_color=C["card"],
                     border_color=C["border"]).pack(side="left")
        return sv, row

    # ── Login ─────────────────────────────────────────────────────────────────

    def show_login_interface(self):
        self._cancel_auto_refresh()
        self.configure(fg_color=COLOR_BG_DARK)
        for w in self.winfo_children():
            w.destroy()

        frame = ctk.CTkFrame(self, width=440, height=560,
                             fg_color=COLOR_SURFACE_DARK,
                             border_width=1, border_color=COLOR_BORDER_DARK,
                             corner_radius=8)
        frame.place(relx=0.5, rely=0.5, anchor="center")
        frame.pack_propagate(False)

        hotel = self.db.get_setting("hotel_name", "Edlivky Hotel")
        ctk.CTkLabel(frame, text=hotel.upper(),
                     font=("Helvetica", 15, "bold"),
                     text_color=COLOR_ACCENT_GOLD).pack(pady=(50, 6))
        ctk.CTkLabel(frame, text="SECURE ACCESS PORTAL  V4.7",
                     font=("Helvetica", 10),
                     text_color=COLOR_MUTED_DARK).pack(pady=(0, 30))

        user_e = ctk.CTkEntry(frame, placeholder_text="Username", width=340, height=46,
                              fg_color=COLOR_CARD_DARK, border_color=COLOR_BORDER_DARK,
                              text_color=COLOR_TEXT_DARK)
        user_e.pack(pady=10)

        pass_e = ctk.CTkEntry(frame, placeholder_text="Password", show="*",
                              width=340, height=46,
                              fg_color=COLOR_CARD_DARK, border_color=COLOR_BORDER_DARK,
                              text_color=COLOR_TEXT_DARK)
        pass_e.pack(pady=10)

        err_lbl = ctk.CTkLabel(frame, text="", font=("Helvetica", 11),
                               text_color=COLOR_DANGER, wraplength=320)
        err_lbl.pack(pady=(4, 0))

        def login(event=None):
            u = user_e.get().strip()
            p = pass_e.get()
            if not u or not p:
                err_lbl.configure(text="Username and password are required.")
                return
            # check lockout
            locked, mins = self.db.is_locked_out(u)
            if locked:
                err_lbl.configure(text=f"Account locked. Try again in {mins} minute(s).")
                return
            if self.db.verify_credentials(u, p):
                self.db.clear_failed_logins(u)
                self.current_user = u
                self.current_role = self.db.get_user_role(u)
                self.db.log_activity(u, "Login", f"Logged in as {self.current_role}.")
                self._last_activity = datetime.now()
                self.load_main_application()
            else:
                count, locked_now = self.db.record_failed_login(u)
                if locked_now:
                    err_lbl.configure(text="Too many failed attempts. Account locked for 5 minutes.")
                else:
                    remaining = 5 - count
                    err_lbl.configure(
                        text=f"Invalid username or password. {remaining} attempt(s) remaining.")
                pass_e.delete(0, "end")

        user_e.bind("<Return>", login)
        pass_e.bind("<Return>", login)

        ctk.CTkButton(frame, text="Sign In", fg_color=COLOR_ACCENT_GOLD,
                      text_color=COLOR_SURFACE_DARK, hover_color="#B8972F",
                      font=("Helvetica", 12, "bold"), width=340, height=46,
                      command=login).pack(pady=(18, 0))

    # ── Shell ─────────────────────────────────────────────────────────────────

    def load_main_application(self):
        for w in self.winfo_children():
            w.destroy()
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.update_style_theme()
        self.create_sidebar()
        self.create_content()
        self.show_dashboard()
        self._bind_keyboard_shortcuts()
        self._schedule_auto_refresh()
        self._session_timeout_job = self.after(60000, self._check_session_timeout)
        self.after(2000, self._check_night_audit_reminder)

    def _bind_keyboard_shortcuts(self):
        self.bind_all("<Control-n>", lambda e: self.open_booking_modal(lambda: None))
        self.bind_all("<Control-N>", lambda e: self.open_booking_modal(lambda: None))
        self.bind_all("<Control-r>", lambda e: self._refresh_current())
        self.bind_all("<Control-R>", lambda e: self._refresh_current())
        self.bind_all("<Control-h>", lambda e: self._nav_click("Housekeeping", self.show_housekeeping))
        self.bind_all("<Control-H>", lambda e: self._nav_click("Housekeeping", self.show_housekeeping))

    def _refresh_current(self):
        if hasattr(self, "_current_page"):
            self._current_page()
        self.toast("Page refreshed", "info", 1500)

    def _schedule_auto_refresh(self):
        self._cancel_auto_refresh()
        try:
            mins = int(self.db.get_setting("auto_refresh_minutes", "5"))
        except ValueError:
            mins = 5
        if mins > 0:
            ms = mins * 60 * 1000
            self._auto_refresh_job = self.after(ms, self._auto_refresh_tick)

    def _auto_refresh_tick(self):
        if hasattr(self, "_current_page") and self._current_page == self.show_dashboard:
            self.show_dashboard()
        self._schedule_auto_refresh()

    def update_style_theme(self):
        d = self._is_dark()
        s = ttk.Style()
        s.theme_use("default")
        bg  = COLOR_SURFACE_DARK if d else COLOR_SURFACE_LIGHT
        fg  = COLOR_TEXT_DARK    if d else COLOR_TEXT_LIGHT
        hbg = COLOR_BG_DARK      if d else COLOR_BG_LIGHT
        hfg = COLOR_MUTED_DARK   if d else COLOR_MUTED_LIGHT
        s.configure("Treeview", background=bg, foreground=fg,
                    rowheight=38, fieldbackground=bg, borderwidth=0)
        s.map("Treeview", background=[("selected", "#333333" if d else "#D1D1D6")])
        s.configure("Treeview.Heading", background=hbg, foreground=hfg,
                    relief="flat", font=("Helvetica", 10, "bold"))
        s.configure("Vertical.TScrollbar", troughcolor=bg, background=hfg)
        s.map("Treeview", foreground=[("!selected", fg)])

    def create_sidebar(self):
        C = self._colors()
        d = self._is_dark()

        self.sidebar = ctk.CTkFrame(self, width=290, corner_radius=0,
                                    fg_color=C["surf"], border_width=1, border_color=C["border"])
        self.sidebar.grid(row=0, column=0, sticky="nsw")
        self.sidebar.grid_propagate(False)

        bf = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        bf.pack(fill="x", padx=25, pady=(30, 8))
        ctk.CTkLabel(bf, text="EDLIVKY CORE", font=self._font(18, "bold"),
                     text_color=C["text"], anchor="w").pack(fill="x")
        ctk.CTkLabel(bf, text="MANAGEMENT FLIGHT CONTROL  V4.7",
                     font=self._font(8), text_color=C["muted"], anchor="w").pack(fill="x")
        role_color = COLOR_ACCENT_GOLD if self._is_admin() else "#5AC8FA"
        ctk.CTkLabel(bf, text=f"● {self.current_role.upper()}",
                     font=self._font(9, "bold"),
                     text_color=role_color, anchor="w").pack(fill="x", pady=(4, 0))

        # Global search
        search_frame = ctk.CTkFrame(self.sidebar, fg_color=C["card"],
                                    corner_radius=6, border_width=1, border_color=C["border"])
        search_frame.pack(fill="x", padx=15, pady=(8, 4))
        gs_var = tk.StringVar()
        gs_entry = ctk.CTkEntry(search_frame, textvariable=gs_var,
                                placeholder_text="🔍  Global search...",
                                height=34, fg_color="transparent", border_width=0)
        gs_entry.pack(fill="x", padx=8)

        gs_result_frame = ctk.CTkFrame(self.sidebar, fg_color=C["card"],
                                       corner_radius=4, border_width=1, border_color=C["border"])

        def do_global_search(*_):
            q = gs_var.get().strip().lower()
            for w in gs_result_frame.winfo_children():
                w.destroy()
            if len(q) < 2:
                gs_result_frame.pack_forget()
                return
            results = []
            for g in self.db.get_guests():
                full = f"{g[1]} {g[2]}"
                if q in full.lower() or q in (g[3] or "").lower():
                    results.append(("Guest", full, lambda gid=g[0]: self._jump_to_guest(gid)))
            for r in self.db.get_rooms():
                if q in r[0].lower() or q in r[1].lower():
                    results.append(("Room", f"Room {r[0]} ({r[3]})", lambda: self._nav_click("Room Inventory", self.show_rooms)))
            for rv in self.db.get_reservations():
                if q in rv[1].lower() or q in rv[2].lower():
                    results.append(("Booking", f"#{rv[0]} {rv[1]} Rm {rv[2]}", lambda: self._nav_click("Reservation Matrix", self.show_reservations)))
            if not results:
                ctk.CTkLabel(gs_result_frame, text="No results found.", font=self._font(10),
                             text_color=C["muted"]).pack(padx=10, pady=6)
            for rtype, label, action in results[:8]:
                row = ctk.CTkFrame(gs_result_frame, fg_color="transparent", cursor="hand2")
                row.pack(fill="x", padx=4, pady=1)
                ctk.CTkLabel(row, text=rtype, font=self._font(8, "bold"),
                             text_color=COLOR_ACCENT_GOLD, width=55, anchor="w").pack(side="left", padx=(4, 2))
                ctk.CTkLabel(row, text=label, font=self._font(10),
                             text_color=C["text"], anchor="w").pack(side="left")
                row.bind("<Button-1>", lambda e, a=action: (gs_result_frame.pack_forget(), gs_var.set(""), a()))
            gs_result_frame.pack(fill="x", padx=15, pady=(0, 4))

        gs_var.trace_add("write", do_global_search)

        # Logout
        lf = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        lf.pack(side="bottom", fill="x", padx=15, pady=18)
        ctk.CTkButton(lf, text="Sign Out", font=self._font(12, "bold"),
                      fg_color="transparent", text_color=COLOR_DANGER,
                      hover_color="#2C1616" if d else "#FCE8E6",
                      height=40, command=self.terminate_session).pack(fill="x")
        ctk.CTkFrame(self.sidebar, height=1, fg_color=C["border"]).pack(
            side="bottom", fill="x", padx=15)

        menu = [
            ("Dashboard Overview",  self.show_dashboard),
            ("Room Inventory",      self.show_rooms),
            ("Guest Registry",      self.show_guests),
            ("Reservation Matrix",  self.show_reservations),
            ("Financial Ledger",    self.show_payments),
            ("Housekeeping",        self.show_housekeeping),
            ("Forensic Audit Logs", self.show_activity_logs),
            ("Night Audit",         self.show_night_audit),
            ("Control Preferences", self.show_settings),
        ]
        self._nav_btns = []
        for label, cmd in menu:
            btn = ctk.CTkButton(self.sidebar, text=label, anchor="w",
                                font=self._font(12), fg_color="transparent",
                                text_color=C["muted"], hover_color=C["card"],
                                height=40, corner_radius=4,
                                command=lambda c=cmd, lbl=label: self._nav_click(lbl, c))
            btn.pack(fill="x", padx=15, pady=1)
            self._nav_btns.append((btn, label))

    def _jump_to_guest(self, guest_id):
        self._nav_click("Guest Registry", self.show_guests)

    def _nav_click(self, active, cmd):
        C = self._colors()
        for btn, label in self._nav_btns:
            btn.configure(text_color=COLOR_ACCENT_GOLD if label == active else C["muted"])
        self._current_page = cmd
        cmd()

    def terminate_session(self):
        if messagebox.askyesno("Sign Out", "Sign out and return to the login screen?"):
            self._save_window_state()
            self.db.log_activity(self.current_user, "Sign Out", "Session ended.")
            self.current_user = None
            self.current_role = None
            self._cancel_auto_refresh()
            if self._session_timeout_job:
                self.after_cancel(self._session_timeout_job)
            self.show_login_interface()

    def create_content(self):
        self.content = ctk.CTkFrame(self, fg_color=self._colors()["bg"], corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")

    def clear_content(self):
        for w in self.content.winfo_children():
            w.destroy()
        self.content.configure(fg_color=self._colors()["bg"])

    def heading(self, title, subtitle=None):
        C = self._colors()
        hf = ctk.CTkFrame(self.content, fg_color="transparent")
        hf.pack(fill="x", padx=40, pady=(28, 14))
        ctk.CTkLabel(hf, text=title.upper(), font=self._font(22, "bold"),
                     text_color=C["text"]).pack(anchor="w")
        if subtitle:
            ctk.CTkLabel(hf, text=subtitle, font=self._font(11),
                         text_color=C["muted"]).pack(anchor="w", pady=(2, 0))

    # ── Dashboard ─────────────────────────────────────────────────────────────

    def show_dashboard(self):
        self._current_page = self.show_dashboard
        self.clear_content()
        self.heading("Dashboard Overview",
                     "Real-time occupancy metrics and financial stream indexes.")
        occ, avail, res, rev, clean, rev_this, rev_last = self.db.get_dashboard_stats()
        C = self._colors()

        # Stat cards — row 1: basic stats
        sf = ctk.CTkFrame(self.content, fg_color="transparent")
        sf.pack(fill="x", padx=30, pady=(0, 8))
        for title, value, color in [
            ("OCCUPIED",       str(occ),          COLOR_ACCENT_GOLD),
            ("AVAILABLE",      str(avail),         COLOR_SUCCESS),
            ("ACTIVE LEASES",  str(res),           C["text"]),
            ("NEEDS CLEANING", str(clean),         "#5AC8FA"),
            ("GROSS REVENUE",  f"NGN {rev:,.0f}",  COLOR_ACCENT_GOLD),
        ]:
            card = ctk.CTkFrame(sf, fg_color=C["card"], corner_radius=6,
                                height=110, border_width=1, border_color=C["border"])
            card.pack(side="left", expand=True, fill="both", padx=6)
            card.pack_propagate(False)
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="both", expand=True, padx=16, pady=14)
            ctk.CTkLabel(inner, text=title, font=self._font(9, "bold"),
                         text_color=C["muted"], anchor="w").pack(fill="x")
            ctk.CTkLabel(inner, text=value, font=self._font(20, "bold"),
                         text_color=color, anchor="w").pack(fill="x", pady=(8, 0))

        # Revenue comparison — This Month vs Last Month
        now = datetime.now()
        this_m_label = now.strftime("%b %Y")
        if now.month == 1:
            last_m_label = f"Dec {now.year-1}"
        else:
            last_m_label = (now.replace(day=1) - timedelta(days=1)).strftime("%b %Y")

        rev_row = ctk.CTkFrame(self.content, fg_color="transparent")
        rev_row.pack(fill="x", padx=30, pady=(0, 8))
        for label, value, color in [
            (f"THIS MONTH ({this_m_label})", f"NGN {rev_this:,.0f}", COLOR_SUCCESS),
            (f"LAST MONTH ({last_m_label})", f"NGN {rev_last:,.0f}", C["muted"]),
        ]:
            rcard = ctk.CTkFrame(rev_row, fg_color=C["card"], corner_radius=6,
                                 height=90, border_width=1, border_color=COLOR_ACCENT_GOLD)
            rcard.pack(side="left", expand=True, fill="both", padx=6)
            rcard.pack_propagate(False)
            inner = ctk.CTkFrame(rcard, fg_color="transparent")
            inner.pack(fill="both", expand=True, padx=16, pady=10)
            ctk.CTkLabel(inner, text=label, font=self._font(9, "bold"),
                         text_color=C["muted"], anchor="w").pack(fill="x")
            diff_txt = ""
            if label.startswith("THIS"):
                diff = rev_this - rev_last
                sign = "▲" if diff >= 0 else "▼"
                diff_color = COLOR_SUCCESS if diff >= 0 else COLOR_DANGER
                diff_txt = f"  {sign} NGN {abs(diff):,.0f} vs last month"
            ctk.CTkLabel(inner, text=value, font=self._font(18, "bold"),
                         text_color=color, anchor="w").pack(fill="x", pady=(4, 0))
            if diff_txt:
                ctk.CTkLabel(inner, text=diff_txt, font=self._font(9),
                             text_color=diff_color if diff >= 0 else COLOR_DANGER,
                             anchor="w").pack(fill="x")

        # Charts + Upcoming in a horizontal layout
        bottom = ctk.CTkFrame(self.content, fg_color="transparent")
        bottom.pack(fill="both", expand=True, padx=30, pady=(0, 16))

        # 7-day occupancy chart
        chart_frame = ctk.CTkFrame(bottom, fg_color=C["card"],
                                   corner_radius=6, border_width=1, border_color=C["border"])
        chart_frame.pack(side="left", fill="both", expand=True, padx=(0, 8))
        ctk.CTkLabel(chart_frame, text="7-DAY OCCUPANCY TREND",
                     font=self._font(11, "bold"),
                     text_color=C["muted"]).pack(anchor="w", padx=20, pady=(14, 0))

        history = self.db.get_occupancy_history(7)
        canvas_bg = COLOR_CARD_DARK if self._is_dark() else COLOR_CARD_LIGHT

        cv = tk.Canvas(chart_frame, bg=canvas_bg, highlightthickness=0, height=140)
        cv.pack(fill="x", padx=20, pady=(8, 14))

        def draw_chart(event=None):
            cv.delete("all")
            w = cv.winfo_width(); h = cv.winfo_height()
            if w < 10 or h < 10:
                return
            pad_l, pad_r, pad_t, pad_b = 40, 20, 14, 30
            chart_w = w - pad_l - pad_r
            chart_h = h - pad_t - pad_b
            max_total = max(t for _, _, t in history) if history else 1
            bar_w = chart_w / (len(history) * 1.6)
            gap   = chart_w / len(history)
            text_color  = COLOR_TEXT_DARK  if self._is_dark() else COLOR_TEXT_LIGHT
            muted_color = COLOR_MUTED_DARK if self._is_dark() else COLOR_MUTED_LIGHT
            for pct in (0.25, 0.5, 0.75, 1.0):
                y = pad_t + chart_h - (chart_h * pct)
                cv.create_line(pad_l, y, w - pad_r, y,
                               fill=COLOR_BORDER_DARK if self._is_dark() else COLOR_BORDER_LIGHT,
                               dash=(3, 4))
                cv.create_text(pad_l - 4, y, text=f"{int(pct*100)}%",
                               anchor="e", font=("Helvetica", 7), fill=muted_color)
            for i, (label, cnt, total) in enumerate(history):
                x_center = pad_l + gap * i + gap / 2
                bar_h = (cnt / max_total) * chart_h if max_total else 0
                x0 = x_center - bar_w / 2; x1 = x_center + bar_w / 2
                y0 = pad_t + chart_h - bar_h; y1 = pad_t + chart_h
                cv.create_rectangle(x0, y0, x1, y1, fill=COLOR_ACCENT_GOLD, outline="", width=0)
                cv.create_text(x_center, pad_t + chart_h + 10, text=label,
                               font=("Helvetica", 7), fill=muted_color, anchor="n")
                if cnt > 0:
                    cv.create_text(x_center, y0 - 4, text=str(cnt),
                                   font=("Helvetica", 8, "bold"), fill=text_color, anchor="s")

        cv.bind("<Configure>", draw_chart)
        self.after(100, draw_chart)

        # Upcoming arrivals panel
        arr_frame = ctk.CTkFrame(bottom, fg_color=C["card"],
                                 corner_radius=6, border_width=1, border_color=C["border"],
                                 width=300)
        arr_frame.pack(side="left", fill="both", padx=(8, 0))
        arr_frame.pack_propagate(False)
        ctk.CTkLabel(arr_frame, text="UPCOMING ARRIVALS (7 DAYS)",
                     font=self._font(11, "bold"),
                     text_color=C["muted"]).pack(anchor="w", padx=16, pady=(14, 6))
        ctk.CTkFrame(arr_frame, height=1, fg_color=C["border"]).pack(fill="x", padx=16)

        arrivals = self.db.get_upcoming_arrivals(7)
        arr_scroll = ctk.CTkScrollableFrame(arr_frame, fg_color="transparent")
        arr_scroll.pack(fill="both", expand=True, padx=8, pady=8)
        if not arrivals:
            ctk.CTkLabel(arr_scroll, text="No arrivals in the next 7 days.",
                         font=self._font(10), text_color=C["muted"]).pack(pady=20)
        for guest, room, ci, co in arrivals:
            arow = ctk.CTkFrame(arr_scroll, fg_color=C["bg"], corner_radius=4)
            arow.pack(fill="x", pady=2, padx=4)
            inner = ctk.CTkFrame(arow, fg_color="transparent")
            inner.pack(fill="x", padx=8, pady=6)
            ctk.CTkLabel(inner, text=guest, font=self._font(11, "bold"),
                         text_color=C["text"], anchor="w").pack(fill="x")
            ctk.CTkLabel(inner, text=f"Room {room}  ·  {ci} → {co}",
                         font=self._font(9), text_color=C["muted"], anchor="w").pack(fill="x")

    # ── Room Inventory ────────────────────────────────────────────────────────

    def show_rooms(self):
        self._current_page = self.show_rooms
        self.clear_content()
        self.heading("Room Inventory", "Manage rooms, filter by status, bulk update, rate history.")
        C = self._colors()

        ctrl = ctk.CTkFrame(self.content, fg_color="transparent")
        ctrl.pack(fill="x", padx=40, pady=(0, 8))

        tf = ctk.CTkFrame(self.content, fg_color=C["surf"],
                          corner_radius=4, border_width=1, border_color=C["border"])
        tf.pack(fill="both", expand=True, padx=40, pady=(0, 20))

        columns = ("Room No.", "Type", "Rate (NGN)", "Status", "Notes")
        tree = self._scrolled_tree(tf, columns,
                                   {"Room No.": 100, "Type": 200, "Rate (NGN)": 150,
                                    "Status": 150, "Notes": 250},
                                   multi_select=True)

        current_filter = {"v": "All"}

        def rows_for_filter(status="All"):
            return [(r[0], r[1], f"NGN {r[2]:,.2f}", r[3], r[4] or "")
                    for r in self.db.get_rooms(status)]

        search_var = {"sv": None}

        def load(status=None):
            if status:
                current_filter["v"] = status
            sv_ref = search_var["sv"]
            q = sv_ref.get().lower() if sv_ref is not None else ""
            for i in tree.get_children():
                tree.delete(i)
            for row in rows_for_filter(current_filter["v"]):
                if q == "" or any(q in str(v).lower() for v in row):
                    tree.insert("", "end", values=row)

        for label in ("All", "Available", "Occupied", "Maintenance", "Needs Cleaning"):
            ctk.CTkButton(ctrl, text=label, width=118, height=32,
                          fg_color=C["card"], text_color=C["text"],
                          border_width=1, border_color=C["border"], hover_color=C["surf"],
                          command=lambda v=label: load(v)).pack(side="left", padx=2)

        self._export_btn(ctrl, tree, list(columns), "rooms.csv")

        if self._is_admin():
            ctk.CTkButton(ctrl, text="+ Add Room", width=110, height=32,
                          fg_color=COLOR_ACCENT_GOLD, text_color=COLOR_SURFACE_DARK,
                          hover_color="#B8972F", font=self._font(11, "bold"),
                          command=lambda: self.open_room_modal(load)).pack(side="right", padx=(4, 0))

        ctk.CTkButton(ctrl, text="Block Room", width=100, height=32,
                      fg_color=C["card"], text_color=COLOR_WARN,
                      border_width=1, border_color=COLOR_WARN,
                      command=lambda: self.open_block_room_modal(load)).pack(side="right", padx=4)

        sv, srow = self._search_row(tf, "Room number, type, status, notes...")
        search_var["sv"] = sv
        sv.trace_add("write", lambda *_: load())

        def get_sel_vals():
            sel = tree.selection()
            if not sel:
                return None
            return tree.item(sel[0])["values"]

        def get_all_sel_nums():
            return [tree.item(s)["values"][0] for s in tree.selection()]

        def edit_room():
            vals = get_sel_vals()
            if vals:
                self.open_room_modal(load, edit_values=vals)

        def set_maintenance():
            vals = get_sel_vals()
            if vals:
                self.open_maintenance_prompt(vals[0], load)

        def change_status(new_status):
            nums = get_all_sel_nums()
            if not nums:
                return
            if len(nums) > 1:
                if messagebox.askyesno("Bulk Update",
                                       f"Set {len(nums)} room(s) to '{new_status}'?"):
                    if self.db.update_room_status_bulk(nums, new_status):
                        for n in nums:
                            self.db.log_activity(self.current_user, "Bulk Status Change",
                                                 f"Room {n} → {new_status}")
                        load()
                        self.toast(f"{len(nums)} rooms set to {new_status}", "success")
            else:
                vals = get_sel_vals()
                if not vals:
                    return
                price = float(vals[2].replace("NGN", "").replace(",", "").strip())
                if self.db.update_room(vals[0], vals[1], price, new_status, vals[4] or ""):
                    self.db.log_activity(self.current_user, "Room Status Changed",
                                         f"Room {vals[0]} → {new_status}")
                    load()

        def del_room():
            vals = get_sel_vals()
            if vals and messagebox.askyesno("Delete Room",
                                            f"Permanently delete room {vals[0]}?"):
                if self.db.delete_room(vals[0]):
                    self.db.log_activity(self.current_user, "Room Deleted",
                                         f"Room {vals[0]} removed.")
                    load()

        def view_rate_history():
            vals = get_sel_vals()
            if not vals:
                return
            hist = self.db.get_rate_history(vals[0])
            m = self._modal(f"Rate History — Room {vals[0]}", w=520, h=400)
            ctk.CTkLabel(m, text=f"RATE HISTORY — ROOM {vals[0]}",
                         font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(20, 10))
            cols = ("Old Rate", "New Rate", "Changed At", "Changed By")
            h_tree = ttk.Treeview(m, columns=cols, show="headings", height=10)
            for col, w_ in zip(cols, (120, 120, 160, 120)):
                h_tree.heading(col, text=col.upper(), anchor="w")
                h_tree.column(col, anchor="w", width=w_)
            for row in hist:
                h_tree.insert("", "end", values=(
                    f"NGN {row[0]:,.2f}", f"NGN {row[1]:,.2f}", row[2], row[3]))
            h_tree.pack(fill="both", expand=True, padx=20, pady=10)
            if not hist:
                ctk.CTkLabel(m, text="No rate changes recorded.",
                             font=self._font(11), text_color=C["muted"]).pack()

        ctx = [
            ("Edit Room",               edit_room),
            ("View Rate History",        view_rate_history),
            ("---", None),
            ("Set → Available",          lambda: change_status("Available")),
            ("Set → Needs Cleaning",     lambda: change_status("Needs Cleaning")),
            ("Set → Maintenance",        set_maintenance),
        ]
        if self._is_admin():
            ctx += [("---", None), ("Delete Room", del_room)]
        attach_context_menu(tree, ctx)
        load()

    def open_block_room_modal(self, reload_cb):
        C = self._colors()
        m = self._modal("Block Room / Maintenance Window", w=460, h=420)
        ctk.CTkLabel(m, text="BLOCK ROOM FOR DATE RANGE",
                     font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(22, 10))

        rooms = [r[0] for r in self.db.get_rooms("All")]
        r_box = self._combo(m, rooms if rooms else ["No rooms"])
        start = self._field(m, "Start Date  YYYY-MM-DD")
        start.insert(0, datetime.now().strftime("%Y-%m-%d"))
        end = self._field(m, "End Date  YYYY-MM-DD")
        reason = self._field(m, "Reason (e.g. Renovation, VIP hold)")
        er = self._err_label(m)

        def save():
            if not start.get().strip() or not end.get().strip():
                er.configure(text="Both dates required."); return
            if not reason.get().strip():
                er.configure(text="Reason required."); return
            try:
                d_s = datetime.strptime(start.get().strip(), "%Y-%m-%d")
                d_e = datetime.strptime(end.get().strip(), "%Y-%m-%d")
                if d_e <= d_s:
                    er.configure(text="End date must be after start date."); return
            except ValueError:
                er.configure(text="Use YYYY-MM-DD format."); return
            rnum = r_box.get()
            if self.db.add_room_block(rnum, start.get().strip(), end.get().strip(),
                                      reason.get().strip(), self.current_user):
                self.db.log_activity(self.current_user, "Room Blocked",
                                     f"Room {rnum} blocked {start.get().strip()} → {end.get().strip()}: {reason.get().strip()}")
                m.destroy()
                reload_cb()
                self.toast(f"Room {rnum} blocked successfully", "success")
            else:
                er.configure(text="Failed to save block.")

        self._gold_btn(m, "Save Block", save)

    def open_maintenance_prompt(self, room_number, reload_cb):
        C = self._colors()
        m = self._modal(f"Maintenance — Room {room_number}", w=440, h=440)
        ctk.CTkLabel(m, text=f"LOG MAINTENANCE — ROOM {room_number}",
                     font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(22, 10))

        reason = ctk.CTkEntry(m, placeholder_text="Reason / issue description",
                              width=360, fg_color=C["card"], border_color=C["border"])
        reason.pack(pady=8)
        expected = ctk.CTkEntry(m, placeholder_text="Expected fix date (YYYY-MM-DD, optional)",
                                width=360, fg_color=C["card"], border_color=C["border"])
        expected.pack(pady=8)

        ctk.CTkLabel(m, text="Priority:", font=self._font(11),
                     text_color=C["muted"]).pack(anchor="w", padx=50)
        priority_cb = ctk.CTkComboBox(m, values=list(PRIORITY_LEVELS), width=360,
                                      fg_color=C["card"], border_color=C["border"])
        priority_cb.set("Medium")
        priority_cb.pack(pady=4)

        er = self._err_label(m)

        def save():
            if not reason.get().strip():
                er.configure(text="Please enter a reason."); return
            rooms = self.db.get_rooms("All")
            for r in rooms:
                if r[0] == room_number:
                    self.db.update_room(room_number, r[1], r[2], "Maintenance", r[4] or "")
                    break
            self.db.add_maintenance_request(
                room_number, reason.get().strip(),
                expected.get().strip() or "TBD", self.current_user, priority_cb.get())
            self.db.log_activity(self.current_user, "Maintenance Logged",
                                 f"Room {room_number}: {reason.get().strip()} [{priority_cb.get()}]")
            m.destroy()
            reload_cb()
            self.toast(f"Maintenance logged for room {room_number}", "warn")

        self._gold_btn(m, "Log & Set to Maintenance", save, width=360)

    def open_room_modal(self, reload_cb, edit_values=None):
        C = self._colors()
        editing = edit_values is not None
        m = self._modal("Edit Room" if editing else "Add Room", w=440, h=520)
        ctk.CTkLabel(m, text="EDIT ROOM" if editing else "ADD NEW ROOM",
                     font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(25, 10))

        r_num    = self._field(m, "Room Number")
        r_type   = self._combo(m, ["Standard Single", "Deluxe Double", "Executive Suite"])
        r_price  = self._field(m, "Price (NGN)")
        r_status = self._combo(m, list(ALL_ROOM_STATUSES))
        r_notes  = ctk.CTkEntry(m, placeholder_text="Notes (optional, e.g. 'sea view')",
                                width=340, fg_color=C["card"], border_color=C["border"])
        r_notes.pack(pady=8)
        err      = self._err_label(m)

        if editing:
            r_num.insert(0, edit_values[0])
            r_num.configure(state="disabled")
            r_type.set(edit_values[1])
            r_price.insert(0, edit_values[2].replace("NGN", "").replace(",", "").strip())
            st = str(edit_values[3])
            r_status.set(st if st in ALL_ROOM_STATUSES else "Available")
            if len(edit_values) > 4 and edit_values[4]:
                r_notes.insert(0, edit_values[4])

        def save():
            num = r_num.get().strip() if not editing else edit_values[0]
            try:
                price = float(r_price.get().replace(",", "").strip())
            except ValueError:
                err.configure(text="Price must be a number."); return
            status_val = r_status.get()
            notes_val  = r_notes.get().strip()
            if editing:
                if self.db.update_room(num, r_type.get(), price, status_val, notes_val,
                                       changed_by=self.current_user):
                    self.db.log_activity(self.current_user, "Room Updated",
                                         f"Room {num}: {r_type.get()}, NGN {price}, {status_val}")
                    m.destroy(); reload_cb()
                else:
                    err.configure(text="Update failed.")
            else:
                if not num:
                    err.configure(text="Room number required."); return
                ok, msg = self.db.add_room(num, r_type.get(), price, status_val, notes_val)
                if ok:
                    self.db.log_activity(self.current_user, "Room Added", f"Room {num} added.")
                    m.destroy(); reload_cb()
                else:
                    err.configure(text=msg)

        self._gold_btn(m, "Save Changes" if editing else "Add Room", save)

    # ── Housekeeping ──────────────────────────────────────────────────────────

    def show_housekeeping(self):
        self._current_page = self.show_housekeeping
        self.clear_content()
        self.heading("Housekeeping",
                     "Rooms needing cleaning after checkout. Open maintenance tickets.")
        C = self._colors()

        # Maintenance requests section
        maint_frame = ctk.CTkFrame(self.content, fg_color=C["card"],
                                   corner_radius=6, border_width=1, border_color=C["border"])
        maint_frame.pack(fill="x", padx=40, pady=(0, 14))

        mf_header = ctk.CTkFrame(maint_frame, fg_color="transparent")
        mf_header.pack(fill="x", padx=18, pady=(12, 6))
        ctk.CTkLabel(mf_header, text="OPEN MAINTENANCE TICKETS",
                     font=self._font(12, "bold"), text_color=COLOR_DANGER).pack(side="left")

        m_cols = ("ID", "Room", "Priority", "Reason", "Reported At", "By", "Expected Fix")
        m_tree = ttk.Treeview(maint_frame, columns=m_cols, show="headings", height=5)
        for col, w in zip(m_cols, (40, 70, 80, 260, 160, 100, 130)):
            m_tree.heading(col, text=col.upper(), anchor="w")
            m_tree.column(col, anchor="w", width=w)
        # priority tag colors
        for p, col in PRIORITY_COLORS.items():
            m_tree.tag_configure(p, foreground=col)
        m_sb = ttk.Scrollbar(maint_frame, orient="vertical", command=m_tree.yview)
        m_tree.configure(yscrollcommand=m_sb.set)

        maint_inner = ctk.CTkFrame(maint_frame, fg_color="transparent")
        maint_inner.pack(fill="x", padx=10, pady=(0, 10))
        m_tree.pack(in_=maint_inner, side="left", fill="x", expand=True)
        m_sb.pack(in_=maint_inner, side="right", fill="y")

        def load_maint():
            for i in m_tree.get_children():
                m_tree.delete(i)
            for r in self.db.get_maintenance_requests(open_only=True):
                priority = r[7] if len(r) > 7 else "Medium"
                m_tree.insert("", "end",
                              values=(r[0], r[1], priority, r[2], r[3], r[4], r[5] or "TBD"),
                              tags=(priority,))

        def resolve_ticket():
            sel = m_tree.selection()
            if not sel:
                return
            vals = m_tree.item(sel[0])["values"]
            # ask for resolution note
            note_win = self._modal(f"Resolve Ticket #{vals[0]}", w=440, h=300)
            ctk.CTkLabel(note_win, text=f"RESOLVE TICKET #{vals[0]} — ROOM {vals[1]}",
                         font=self._font(12, "bold"), text_color=C["text"]).pack(pady=(22, 10))
            note_e = ctk.CTkEntry(note_win,
                                   placeholder_text="Resolution note (optional)",
                                   width=360, fg_color=C["card"], border_color=C["border"])
            note_e.pack(pady=8)

            def confirm():
                self.db.resolve_maintenance_request(vals[0], note_e.get().strip())
                self.db.log_activity(self.current_user, "Maintenance Resolved",
                                     f"Ticket #{vals[0]}, Room {vals[1]}: {note_e.get().strip()}")
                note_win.destroy()
                load_maint()
                self.toast(f"Ticket #{vals[0]} resolved", "success")

            self._gold_btn(note_win, "Mark as Resolved", confirm, width=360)

        attach_context_menu(m_tree, [("✓ Mark Resolved", resolve_ticket)])
        load_maint()

        # Rooms needing cleaning
        ctrl_hk = ctk.CTkFrame(self.content, fg_color="transparent")
        ctrl_hk.pack(fill="x", padx=40, pady=(4, 4))
        ctk.CTkLabel(ctrl_hk, text="ROOMS NEEDING CLEANING",
                     font=self._font(12, "bold"),
                     text_color=C["text"]).pack(side="left")

        def export_cleaning_list():
            rooms = self.db.get_rooms("Needs Cleaning")
            if not rooms:
                messagebox.showinfo("Cleaning Queue", "No rooms need cleaning.")
                return
            today = datetime.now().strftime("%Y-%m-%d")
            hotel = self._hotel_name()
            lines = [
                "=" * 52,
                f"  {hotel.upper()} — HOUSEKEEPING CLEANING QUEUE",
                f"  Date: {today}",
                "=" * 52,
            ]
            for r in rooms:
                lines.append(f"  Room {r[0]}  |  {r[1]}  |  {r[4] or 'No notes'}")
            lines += ["=" * 52, f"  Total rooms to clean: {len(rooms)}", ""]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"cleaning_queue_{today}.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                self.toast("Cleaning queue exported", "success")

        ctk.CTkButton(ctrl_hk, text="⬇ Export Cleaning List", width=180, height=32,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=export_cleaning_list).pack(side="right")

        tf = ctk.CTkFrame(self.content, fg_color=C["surf"],
                          corner_radius=4, border_width=1, border_color=C["border"])
        tf.pack(fill="both", expand=True, padx=40, pady=(0, 20))

        cols = ("Room No.", "Type", "Rate (NGN)", "Notes")
        tree = self._scrolled_tree(tf, cols,
                                   {"Room No.": 130, "Type": 220, "Rate (NGN)": 150, "Notes": 280})

        def load_clean():
            for i in tree.get_children():
                tree.delete(i)
            for r in self.db.get_rooms("Needs Cleaning"):
                tree.insert("", "end", values=(r[0], r[1], f"NGN {r[2]:,.2f}", r[4] or ""))

        def mark_clean():
            sel = tree.selection()
            if not sel:
                return
            vals = tree.item(sel[0])["values"]
            if messagebox.askyesno("Mark Clean",
                                   f"Mark Room {vals[0]} as clean and set it to Available?"):
                if self.db.mark_room_clean(vals[0]):
                    self.db.log_activity(self.current_user, "Room Cleaned",
                                         f"Room {vals[0]} marked clean → Available.")
                    load_clean()
                    self.toast(f"Room {vals[0]} marked as clean", "success")

        attach_context_menu(tree, [("✓ Mark as Clean", mark_clean)])

        ctk.CTkButton(tf, text="✓ Mark Selected Clean", height=34,
                      fg_color=COLOR_SUCCESS, text_color=COLOR_SURFACE_DARK,
                      hover_color="#27AE60", font=self._font(11, "bold"),
                      command=mark_clean).pack(side="bottom", padx=15, pady=10)

        load_clean()

    # ── Guest Registry ────────────────────────────────────────────────────────

    def show_guests(self):
        self._current_page = self.show_guests
        self.clear_content()
        self.heading("Guest Registry", "Register and manage guest profiles. Blacklist flagged guests.")
        C = self._colors()

        pane = ctk.CTkFrame(self.content, fg_color="transparent")
        pane.pack(fill="both", expand=True, padx=40, pady=(0, 20))

        # Add guest form
        form = ctk.CTkFrame(pane, fg_color=C["card"], width=310,
                            corner_radius=4, border_width=1, border_color=C["border"])
        form.pack(side="left", fill="y", padx=(0, 18))
        form.pack_propagate(False)

        ctk.CTkLabel(form, text="ADD GUEST", font=self._font(12, "bold"),
                     text_color=C["text"]).pack(pady=(22, 12))
        fn = ctk.CTkEntry(form, placeholder_text="First Name", width=266,
                          fg_color=C["surf"], border_color=C["border"])
        fn.pack(pady=5)
        ln = ctk.CTkEntry(form, placeholder_text="Last Name", width=266,
                          fg_color=C["surf"], border_color=C["border"])
        ln.pack(pady=5)
        ph = ctk.CTkEntry(form, placeholder_text="Phone Number", width=266,
                          fg_color=C["surf"], border_color=C["border"])
        ph.pack(pady=5)
        em = ctk.CTkEntry(form, placeholder_text="Email (optional)", width=266,
                          fg_color=C["surf"], border_color=C["border"])
        em.pack(pady=5)
        nt = ctk.CTkEntry(form, placeholder_text="Notes/Preferences (optional)", width=266,
                          fg_color=C["surf"], border_color=C["border"])
        nt.pack(pady=5)
        err = ctk.CTkLabel(form, text="", font=self._font(11),
                           text_color=COLOR_DANGER, wraplength=250)
        err.pack(pady=(4, 0))

        def save_guest():
            if not fn.get().strip() or not ln.get().strip():
                err.configure(text="First and last name required."); return
            if not ph.get().strip():
                err.configure(text="Phone required."); return
            ok, msg = self.db.add_guest(fn.get().strip(), ln.get().strip(),
                                        ph.get().strip(), em.get().strip(), nt.get().strip())
            if ok:
                self.db.log_activity(self.current_user, "Guest Added",
                                     f"{fn.get().strip()} {ln.get().strip()}")
                for e in (fn, ln, ph, em, nt):
                    e.delete(0, "end")
                err.configure(text="")
                reload()
                self.toast("Guest added successfully", "success")
            else:
                err.configure(text=msg)

        ctk.CTkButton(form, text="Add Guest", fg_color=C["surf"],
                      hover_color=C["border"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      width=266, command=save_guest).pack(pady=14)

        # Table
        tf = ctk.CTkFrame(pane, fg_color=C["surf"],
                          corner_radius=4, border_width=1, border_color=C["border"])
        tf.pack(side="left", fill="both", expand=True)

        tb = ctk.CTkFrame(tf, fg_color="transparent")
        tb.pack(fill="x", padx=15, pady=(8, 0))
        sv = tk.StringVar()
        ctk.CTkLabel(tb, text="Search:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(0, 6))
        ctk.CTkEntry(tb, textvariable=sv, placeholder_text="Name, phone, email, notes...",
                     width=240, height=30, fg_color=C["card"],
                     border_color=C["border"]).pack(side="left")

        # "#" = sequential row number; guest_id is stored in treeview iid (not a column)
        columns = ("#", "First Name", "Last Name", "Phone", "Email", "Stays", "Status")
        tree = self._scrolled_tree(tf, columns,
                                   {"#": 42, "First Name": 120, "Last Name": 120,
                                    "Phone": 130, "Email": 175, "Stays": 55, "Status": 80})
        tree.tag_configure("blacklisted", foreground=COLOR_DANGER)
        self._export_btn(tb, tree, list(columns), "guests.csv")

        def reload(*_):
            q = sv.get().lower()
            for i in tree.get_children():
                tree.delete(i)
            row_num = 0
            for row in self.db.get_guests():
                # row: guest_id(0), first(1), last(2), phone(3), email(4),
                #      visit_count(5), blacklisted(6), notes(7)
                if q and not any(q in str(v).lower()
                                 for v in (row[1], row[2], row[3], row[4] or "", row[7] or "")):
                    continue
                row_num += 1
                display = (row_num, row[1], row[2], row[3], row[4] or "",
                           int(row[5]), "⛔ BLOCKED" if row[6] else "✓ OK")
                tags = ("blacklisted",) if row[6] else ()
                # Store guest_id in the iid so all actions can retrieve it
                tree.insert("", "end", iid=str(row[0]), values=display, tags=tags)

        sv.trace_add("write", reload)

        def get_sel_id():
            """Return guest_id (int) of the selected row, or None."""
            sel = tree.selection()
            return int(sel[0]) if sel else None

        def get_sel_vals():
            """Return (guest_id, display_values) or (None, None)."""
            sel = tree.selection()
            if not sel:
                return None, None
            return int(sel[0]), tree.item(sel[0])["values"]

        def edit_guest():
            guest_id, vals = get_sel_vals()
            if vals is None:
                return
            guests = self.db.get_guests()
            guest_data = next((g for g in guests if g[0] == guest_id), None)
            m = self._modal("Edit Guest", w=440, h=460)
            ctk.CTkLabel(m, text="EDIT GUEST", font=self._font(13, "bold"),
                         text_color=C["text"]).pack(pady=(20, 10))
            # vals: (#, First, Last, Phone, Email, Stays, Status)
            f2 = self._field(m, "First Name"); f2.insert(0, vals[1])
            l2 = self._field(m, "Last Name");  l2.insert(0, vals[2])
            p2 = self._field(m, "Phone");      p2.insert(0, vals[3])
            e2 = self._field(m, "Email");      e2.insert(0, vals[4] if vals[4] else "")
            n2 = self._field(m, "Notes/Preferences")
            if guest_data and guest_data[7]:
                n2.insert(0, guest_data[7])
            er = self._err_label(m)

            def do_save():
                if not f2.get().strip() or not l2.get().strip():
                    er.configure(text="Name required."); return
                if self.db.update_guest(guest_id, f2.get().strip(), l2.get().strip(),
                                        p2.get().strip(), e2.get().strip(), n2.get().strip()):
                    self.db.log_activity(self.current_user, "Guest Updated",
                                         f"Guest ID {guest_id} updated.")
                    m.destroy(); reload()
                else:
                    er.configure(text="Update failed.")

            self._gold_btn(m, "Save Changes", do_save)

        def toggle_blacklist():
            guest_id, vals = get_sel_vals()
            if vals is None:
                return
            guests_raw = self.db.get_guests()
            g = next((x for x in guests_raw if x[0] == guest_id), None)
            if not g:
                return
            currently_bl = g[6]
            fname, lname = vals[1], vals[2]
            if currently_bl:
                if messagebox.askyesno("Remove Blacklist",
                                       f"Remove blacklist flag from {fname} {lname}?"):
                    self.db.set_guest_blacklist(guest_id, False)
                    self.db.log_activity(self.current_user, "Guest Unblacklisted",
                                         f"Guest {guest_id} cleared.")
                    reload()
                    self.toast(f"{fname} {lname} removed from blacklist", "success")
            else:
                bwin = self._modal("Blacklist Guest", w=420, h=300)
                ctk.CTkLabel(bwin, text=f"BLACKLIST — {fname.upper()} {lname.upper()}",
                             font=self._font(13, "bold"), text_color=COLOR_DANGER).pack(pady=(22, 10))
                reason_e = self._field(bwin, "Reason for blacklisting")
                er2 = self._err_label(bwin)

                def do_bl():
                    if not reason_e.get().strip():
                        er2.configure(text="Reason required."); return
                    self.db.set_guest_blacklist(guest_id, True, reason_e.get().strip())
                    self.db.log_activity(self.current_user, "Guest Blacklisted",
                                         f"Guest {guest_id}: {reason_e.get().strip()}")
                    bwin.destroy(); reload()
                    self.toast(f"{fname} {lname} blacklisted", "warn")

                ctk.CTkButton(bwin, text="Confirm Blacklist", fg_color=COLOR_DANGER,
                              text_color="white", hover_color="#C0392B",
                              font=self._font(12, "bold"), width=340,
                              command=do_bl).pack(pady=16)

        def view_history():
            guest_id, vals = get_sel_vals()
            if vals is None:
                return
            guest, stays, total_paid = self.db.get_guest_history(guest_id)
            if not guest:
                return
            m = self._modal(f"Stay History — {guest[0]} {guest[1]}", w=700, h=520)
            ctk.CTkLabel(m, text=f"{guest[0].upper()} {guest[1].upper()}  —  STAY HISTORY",
                         font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(20, 4))
            ctk.CTkLabel(m, text=f"Phone: {guest[2]}   Email: {guest[3] or 'N/A'}",
                         font=self._font(10), text_color=C["muted"]).pack()
            ctk.CTkFrame(m, height=1, fg_color=C["border"]).pack(fill="x", padx=20, pady=10)
            h_cols = ("Room", "Type", "Check In", "Check Out", "Status", "Rate")
            h_tree = ttk.Treeview(m, columns=h_cols, show="headings", height=10)
            for col, w in zip(h_cols, (70, 160, 110, 110, 110, 120)):
                h_tree.heading(col, text=col.upper(), anchor="w")
                h_tree.column(col, anchor="w", width=w)
            for s in stays:
                rate = f"NGN {s[5]:,.2f}" if s[5] else "N/A"
                h_tree.insert("", "end", values=(s[0], s[1] or "N/A", s[2], s[3], s[4], rate))
            h_tree.pack(fill="both", expand=True, padx=20)
            summary = ctk.CTkFrame(m, fg_color="transparent")
            summary.pack(fill="x", padx=20, pady=10)
            ctk.CTkLabel(summary, text=f"Total Stays: {len(stays)}",
                         font=self._font(11), text_color=C["muted"]).pack(side="left")
            ctk.CTkLabel(summary, text=f"Total Paid: NGN {total_paid:,.2f}",
                         font=self._font(11, "bold"),
                         text_color=COLOR_ACCENT_GOLD).pack(side="right")

        def gen_receipt():
            guest_id, vals = get_sel_vals()
            if vals is None:
                return
            guest, reservations, payments = self.db.get_guest_receipt(guest_id)
            if not guest:
                return
            hotel = self._hotel_name()
            fname, lname = vals[1], vals[2]
            lines = [
                "=" * 52, f"   {hotel.upper()} — GUEST RECEIPT", "=" * 52,
                f"  Guest:  {guest[0]} {guest[1]}",
                f"  Phone:  {guest[2]}",
                f"  Email:  {guest[3] or 'N/A'}",
                "-" * 52, "  RESERVATIONS", "-" * 52,
            ]
            for rv in reservations:
                lines.append(f"  Room {rv[0]}  {rv[1]} → {rv[2]}  [{rv[3]}]")
            lines += ["-" * 52, "  PAYMENTS", "-" * 52]
            total = 0.0
            for pv in payments:
                lines.append(f"  NGN {pv[0]:>12,.2f}  via {pv[1]}  on {pv[2]}")
                total += pv[0]
            lines += ["-" * 52, f"  TOTAL PAID:  NGN {total:,.2f}", "=" * 52,
                      f"  Printed: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"receipt_{fname}_{lname}.txt".replace(" ", "_"))
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("Receipt Saved", f"Saved to:\n{path}")

        def open_billing():
            guest_id, vals = get_sel_vals()
            if vals is None:
                return
            self.open_billing_modal(guest_id, f"{vals[1]} {vals[2]}")

        def del_guest():
            guest_id, vals = get_sel_vals()
            if vals and messagebox.askyesno(
                    "Delete Guest",
                    f"Delete {vals[1]} {vals[2]}? This also removes their reservations and payments."):
                if self.db.delete_guest(guest_id):
                    self.db.log_activity(self.current_user, "Guest Deleted",
                                         f"Guest ID {guest_id} removed.")
                    reload()

        ctx = [
            ("Stay Billing Calculator",       open_billing),
            ("View Stay History",             view_history),
            ("Edit Guest",                    edit_guest),
            ("Generate Receipt",              gen_receipt),
            ("---", None),
            ("Blacklist / Unblacklist Guest", toggle_blacklist),
        ]
        if self._is_admin():
            ctx += [("---", None), ("Delete Guest", del_guest)]
        attach_context_menu(tree, ctx)
        reload()

    # ── Reservations ──────────────────────────────────────────────────────────

    def show_reservations(self):
        self._current_page = self.show_reservations
        self.clear_content()
        self.heading("Reservation Matrix",
                     "View, create, extend, check out, and cancel reservations.")
        C = self._colors()

        tab_bar = ctk.CTkFrame(self.content, fg_color="transparent")
        tab_bar.pack(fill="x", padx=40, pady=(0, 8))
        body = ctk.CTkFrame(self.content, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=40, pady=(0, 20))

        list_frame = ctk.CTkFrame(body, fg_color="transparent")
        cal_frame  = ctk.CTkFrame(body, fg_color="transparent")
        tab_btns   = []

        def show_tab(name):
            list_frame.pack_forget()
            cal_frame.pack_forget()
            if name == "list":
                list_frame.pack(fill="both", expand=True)
            else:
                cal_frame.pack(fill="both", expand=True)
                build_calendar()
            for b, n in tab_btns:
                b.configure(fg_color=COLOR_ACCENT_GOLD if n == name else C["card"],
                            text_color=COLOR_SURFACE_DARK if n == name else C["text"])

        for label, name in [("List View", "list"), ("Calendar View", "cal")]:
            b = ctk.CTkButton(tab_bar, text=label, width=130, height=32,
                              fg_color=C["card"], text_color=C["text"],
                              border_width=1, border_color=C["border"],
                              command=lambda n=name: show_tab(n))
            b.pack(side="left", padx=(0, 6))
            tab_btns.append((b, name))

        ctk.CTkButton(tab_bar, text="+ New Reservation", width=160, height=32,
                      fg_color=COLOR_ACCENT_GOLD, text_color=COLOR_SURFACE_DARK,
                      hover_color="#B8972F", font=self._font(11, "bold"),
                      command=lambda: self.open_booking_modal(reload_list)).pack(side="right")

        # ── List view ─────────────────────────────────────────────────────────
        tf = ctk.CTkFrame(list_frame, fg_color=C["surf"],
                          corner_radius=4, border_width=1, border_color=C["border"])
        tf.pack(fill="both", expand=True)

        tb = ctk.CTkFrame(tf, fg_color="transparent")
        tb.pack(fill="x", padx=15, pady=(8, 0))
        sv = tk.StringVar()
        ctk.CTkLabel(tb, text="Search:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(0, 6))
        ctk.CTkEntry(tb, textvariable=sv, placeholder_text="Guest, room, status...",
                     width=240, height=30, fg_color=C["card"],
                     border_color=C["border"]).pack(side="left")

        columns = ("Ref", "Guest", "Room", "Check In", "Check Out", "Status", "Deposit")
        tree = self._scrolled_tree(tf, columns,
                                   {"Ref": 55, "Guest": 200, "Room": 80,
                                    "Check In": 110, "Check Out": 110, "Status": 110, "Deposit": 75})
        self._export_btn(tb, tree, list(columns), "reservations.csv")

        today = datetime.now().strftime("%Y-%m-%d")
        tree.tag_configure("late", foreground=COLOR_DANGER)

        def reload_list(*_):
            q = sv.get().lower()
            for i in tree.get_children():
                tree.delete(i)
            for r in self.db.get_reservations():
                dep = "✓ Yes" if r[6] else "No"
                row = (r[0], r[1], r[2], r[3], r[4], r[5].upper(), dep)
                if q and not any(q in str(v).lower() for v in row):
                    continue
                late = r[5] == "Active" and r[4] < today
                tree.insert("", "end", values=row, tags=("late",) if late else ())

        sv.trace_add("write", reload_list)

        def get_sel():
            sel = tree.selection()
            return tree.item(sel[0])["values"] if sel else None

        def do_checkout():
            vals = get_sel()
            if not vals:
                return
            if vals[5] != "ACTIVE":
                messagebox.showwarning("Not Active", "Only active reservations can be checked out.")
                return
            if messagebox.askyesno("Check Out",
                                   f"Check out reservation #{vals[0]}?\nRoom {vals[2]} → Needs Cleaning."):
                if self.db.checkout_reservation(vals[0], vals[2]):
                    self.db.log_activity(self.current_user, "Checkout",
                                         f"Reservation {vals[0]}, Room {vals[2]} checked out.")
                    reload_list()
                    self.toast(f"Reservation #{vals[0]} checked out", "success")

        def do_cancel():
            vals = get_sel()
            if not vals:
                return
            if vals[5] != "ACTIVE":
                messagebox.showwarning("Not Active", "Only active reservations can be cancelled.")
                return
            if messagebox.askyesno("Cancel", f"Cancel reservation #{vals[0]}?"):
                if self.db.cancel_reservation(vals[0], vals[2]):
                    self.db.log_activity(self.current_user, "Reservation Cancelled",
                                         f"Reservation {vals[0]} cancelled.")
                    reload_list()

        def do_extend():
            vals = get_sel()
            if not vals:
                return
            if vals[5] != "ACTIVE":
                messagebox.showwarning("Not Active", "Only active reservations can be extended.")
                return
            ext_win = self._modal(f"Extend Stay — #{vals[0]}", w=420, h=280)
            ctk.CTkLabel(ext_win, text=f"EXTEND STAY — RESERVATION #{vals[0]}",
                         font=self._font(12, "bold"), text_color=C["text"]).pack(pady=(22, 8))
            ctk.CTkLabel(ext_win, text=f"Current check-out: {vals[4]}",
                         font=self._font(11), text_color=C["muted"]).pack()
            new_co = self._field(ext_win, "New Check-Out Date  YYYY-MM-DD")
            er = self._err_label(ext_win)

            def confirm_extend():
                try:
                    new_d = datetime.strptime(new_co.get().strip(), "%Y-%m-%d")
                    old_d = datetime.strptime(vals[4], "%Y-%m-%d")
                    if new_d <= old_d:
                        er.configure(text="New date must be after current check-out."); return
                except ValueError:
                    er.configure(text="Use YYYY-MM-DD format."); return
                if self.db.check_booking_conflict(vals[2], vals[3], new_co.get().strip(), vals[0]):
                    er.configure(text=f"Room {vals[2]} has conflicting booking in that period.")
                    return
                if self.db.extend_reservation(vals[0], new_co.get().strip()):
                    self.db.log_activity(self.current_user, "Stay Extended",
                                         f"Reservation {vals[0]} extended to {new_co.get().strip()}")
                    ext_win.destroy(); reload_list()
                    self.toast(f"Stay extended to {new_co.get().strip()}", "success")

            self._gold_btn(ext_win, "Confirm Extension", confirm_extend)

        def gen_checkin_slip(res_id=None, res_vals=None):
            vals = res_vals or get_sel()
            if not vals:
                return
            hotel = self._hotel_name()
            lines = [
                "=" * 52,
                f"   {hotel.upper()} — CHECK-IN CONFIRMATION",
                "=" * 52,
                f"  Reservation Ref : #{vals[0]}",
                f"  Guest           : {vals[1]}",
                f"  Room            : {vals[2]}",
                f"  Check-In Date   : {vals[3]}",
                f"  Check-Out Date  : {vals[4]}",
                f"  Status          : {vals[5]}",
                f"  Deposit Paid    : {vals[6] if len(vals) > 6 else 'N/A'}",
                "-" * 52,
                f"  Issued by       : {self.current_user}",
                f"  Issued on       : {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                "=" * 52,
                "  Welcome! Enjoy your stay!",
                "",
            ]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"checkin_slip_{vals[0]}.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("Slip Saved", f"Saved to:\n{path}")

        attach_context_menu(tree, [
            ("✓ Check Out",          do_checkout),
            ("↕ Extend Stay",        do_extend),
            ("✗ Cancel Reservation", do_cancel),
            ("---", None),
            ("⬇ Check-In Slip",      gen_checkin_slip),
        ])
        reload_list()

        # ── Calendar view ─────────────────────────────────────────────────────
        cal_ctrl = ctk.CTkFrame(cal_frame, fg_color="transparent")
        cal_ctrl.pack(fill="x", pady=(0, 8))

        now = datetime.now()
        cal_month = {"y": now.year, "m": now.month}

        cal_scroll = ctk.CTkScrollableFrame(cal_frame, fg_color=C["surf"],
                                            corner_radius=4, border_width=1,
                                            border_color=C["border"])
        cal_scroll.pack(fill="both", expand=True)

        cal_lbl = ctk.CTkLabel(cal_ctrl, text="",
                               font=self._font(13, "bold"), text_color=C["text"])
        cal_lbl.pack(side="left", padx=8)

        # Tooltip label
        tooltip_lbl = ctk.CTkLabel(cal_ctrl, text="", font=self._font(10),
                                   text_color=COLOR_ACCENT_GOLD)
        tooltip_lbl.pack(side="left", padx=16)

        def build_calendar():
            for w in cal_scroll.winfo_children():
                w.destroy()
            y, mo = cal_month["y"], cal_month["m"]
            import calendar
            _, days_in_month = calendar.monthrange(y, mo)
            cal_lbl.configure(text=f"{calendar.month_name[mo]} {y}")

            all_rooms = [r[0] for r in self.db.get_rooms("All")]
            reservations = self.db.get_reservations_for_calendar(y, mo)

            booked = {rn: {} for rn in all_rooms}
            for rnum, ci, co, status, gname in reservations:
                if rnum not in booked:
                    booked[rnum] = {}
                try:
                    d_in  = datetime.strptime(ci, "%Y-%m-%d")
                    d_out = datetime.strptime(co, "%Y-%m-%d")
                    for d in range(1, days_in_month + 1):
                        cur_d = datetime(y, mo, d)
                        if d_in <= cur_d < d_out:
                            booked[rnum][d] = (status, gname, ci, co)
                except Exception:
                    pass

            cell_w = 36; hdr_w = 100

            hdr_row = ctk.CTkFrame(cal_scroll, fg_color="transparent")
            hdr_row.pack(fill="x", padx=6, pady=(6, 0))
            ctk.CTkLabel(hdr_row, text="Room", width=hdr_w,
                         font=self._font(9, "bold"),
                         text_color=C["muted"]).pack(side="left")
            for d in range(1, days_in_month + 1):
                ctk.CTkLabel(hdr_row, text=str(d), width=cell_w,
                             font=self._font(8), text_color=C["muted"]).pack(side="left")

            for rnum in all_rooms:
                row = ctk.CTkFrame(cal_scroll, fg_color="transparent")
                row.pack(fill="x", padx=6, pady=1)
                ctk.CTkLabel(row, text=rnum, width=hdr_w,
                             font=self._font(10, "bold"),
                             text_color=C["text"], anchor="w").pack(side="left")
                for d in range(1, days_in_month + 1):
                    if d in booked.get(rnum, {}):
                        st, gn, ci, co = booked[rnum][d]
                        cell_color = COLOR_ACCENT_GOLD if st == "Active" else C["border"]
                        cell = ctk.CTkFrame(row, width=cell_w - 2, height=22,
                                            fg_color=cell_color, corner_radius=2,
                                            cursor="hand2")
                        cell.pack(side="left", padx=1)
                        cell.pack_propagate(False)
                        tip_text = f"{gn}  ·  {ci} → {co}"
                        cell.bind("<Enter>", lambda e, t=tip_text: tooltip_lbl.configure(text=t))
                        cell.bind("<Leave>", lambda e: tooltip_lbl.configure(text=""))
                    else:
                        cell = ctk.CTkFrame(row, width=cell_w - 2, height=22,
                                            fg_color=C["bg"], corner_radius=2)
                        cell.pack(side="left", padx=1)
                        cell.pack_propagate(False)

            legend = ctk.CTkFrame(cal_scroll, fg_color="transparent")
            legend.pack(anchor="w", padx=10, pady=8)
            for color, lbl in [(COLOR_ACCENT_GOLD, "Active"), (C["border"], "Checked Out")]:
                ctk.CTkFrame(legend, width=16, height=16,
                             fg_color=color, corner_radius=2).pack(side="left", padx=(0, 4))
                ctk.CTkLabel(legend, text=lbl, font=self._font(10),
                             text_color=C["muted"]).pack(side="left", padx=(0, 14))

        def prev_month():
            if cal_month["m"] == 1:
                cal_month["m"] = 12; cal_month["y"] -= 1
            else:
                cal_month["m"] -= 1
            build_calendar()

        def next_month():
            if cal_month["m"] == 12:
                cal_month["m"] = 1; cal_month["y"] += 1
            else:
                cal_month["m"] += 1
            build_calendar()

        ctk.CTkButton(cal_ctrl, text="◀", width=36, height=32,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=prev_month).pack(side="left", padx=(0, 2))
        ctk.CTkButton(cal_ctrl, text="▶", width=36, height=32,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=next_month).pack(side="left")

        show_tab("list")

    def open_booking_modal(self, reload_cb):
        C = self._colors()
        m = self._modal("New Reservation", w=480, h=560)
        ctk.CTkLabel(m, text="CREATE RESERVATION", font=self._font(13, "bold"),
                     text_color=C["text"]).pack(pady=(22, 10))

        guests = self.db.get_guests()
        g_opts = [f"{g[0]} • {g[1]} {g[2]}" for g in guests
                  if not g[6]] if guests else ["No guests found"]
        if not g_opts:
            g_opts = ["No available guests"]
        g_box = self._combo(m, g_opts)

        bookable = [r for r in self.db.get_rooms("All")
                    if r[3] not in ("Maintenance", "Needs Cleaning")]
        rooms  = [f"{r[0]}  [{r[3]}]" for r in bookable]
        r_opts = rooms if rooms else ["No available rooms"]
        r_box  = self._combo(m, r_opts)

        ci = self._field(m, "Check-in  YYYY-MM-DD")
        ci.insert(0, datetime.now().strftime("%Y-%m-%d"))
        co = self._field(m, "Check-out  YYYY-MM-DD")

        # Deposit
        dep_var = tk.BooleanVar(value=False)
        dep_frame = ctk.CTkFrame(m, fg_color="transparent")
        dep_frame.pack(pady=4)
        ctk.CTkCheckBox(dep_frame, text="Deposit collected", variable=dep_var,
                        font=self._font(11), text_color=C["text"]).pack(side="left")

        err = self._err_label(m)

        def save():
            if "No guests" in g_opts[0] or "No available" in g_opts[0]:
                err.configure(text="Add a guest first (or no non-blacklisted guests)."); return
            if "No available" in r_opts[0]:
                err.configure(text="No available rooms."); return
            ci_v = ci.get().strip(); co_v = co.get().strip()
            if not ci_v or not co_v:
                err.configure(text="Both dates required."); return
            try:
                d_in  = datetime.strptime(ci_v, "%Y-%m-%d")
                d_out = datetime.strptime(co_v, "%Y-%m-%d")
                if d_out <= d_in:
                    err.configure(text="Check-out must be after check-in."); return
            except ValueError:
                err.configure(text="Use YYYY-MM-DD format."); return
            rnum = r_box.get().split("  [")[0].strip()
            # Check room block
            if self.db.is_room_blocked(rnum, ci_v, co_v):
                err.configure(text=f"Room {rnum} is blocked for that period."); return
            if self.db.check_booking_conflict(rnum, ci_v, co_v):
                err.configure(text=f"Room {rnum} is already booked for overlapping dates."); return
            gid = int(g_box.get().split(" • ")[0])
            # Check blacklist
            bl, bl_reason = self.db.get_guest_blacklist_status(gid)
            if bl:
                err.configure(text=f"Guest is blacklisted: {bl_reason}"); return
            deposit = 1 if dep_var.get() else 0
            ok, res_id = self.db.add_reservation(gid, rnum, ci_v, co_v, deposit)
            if ok:
                self.db.log_activity(self.current_user, "Reservation Created",
                                     f"Room {rnum} → Guest {gid}. Deposit: {bool(deposit)}")
                m.destroy()
                reload_cb()
                self.toast(f"Reservation created for room {rnum}", "success")
                # Offer check-in slip
                if res_id and messagebox.askyesno(
                        "Check-In Slip",
                        f"Reservation #{res_id} created.\nSave check-in slip now?"):
                    res_data = self.db.get_reservation_by_id(res_id)
                    if res_data:
                        slip_vals = list(res_data) + ["✓ Yes" if deposit else "No"]
                        gen_slip_from_data(slip_vals)
            else:
                err.configure(text="Failed to save. Try again.")

        def gen_slip_from_data(vals):
            hotel = self._hotel_name()
            lines = [
                "=" * 52,
                f"   {hotel.upper()} — CHECK-IN CONFIRMATION",
                "=" * 52,
                f"  Reservation Ref : #{vals[0]}",
                f"  Guest           : {vals[1]}",
                f"  Room            : {vals[2]}",
                f"  Check-In Date   : {vals[3]}",
                f"  Check-Out Date  : {vals[4]}",
                f"  Status          : {vals[5]}",
                f"  Deposit Paid    : {vals[6] if len(vals) > 6 else 'N/A'}",
                "-" * 52,
                f"  Issued by       : {self.current_user}",
                f"  Issued on       : {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                "=" * 52,
                "  Welcome! Enjoy your stay!",
                "",
            ]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"checkin_slip_{vals[0]}.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("Slip Saved", f"Saved to:\n{path}")

        self._gold_btn(m, "Confirm Reservation", save)

    # ── Stay Billing Calculator ───────────────────────────────────────────────

    def open_billing_modal(self, guest_id, guest_name):
        C = self._colors()
        m = self._modal(f"Stay Billing — {guest_name}", w=780, h=620)
        ctk.CTkLabel(m, text=f"STAY BILLING CALCULATOR  —  {guest_name.upper()}",
                     font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(18, 4))

        # Reservation selector
        res_list = self.db.get_guest_active_reservations(guest_id)
        res_var = tk.StringVar()
        res_map = {}   # display_str → reservation row
        for r in res_list:
            try:
                ci = r[4]; co = r[5]
                nights = max(1, (datetime.strptime(co, "%Y-%m-%d") -
                                 datetime.strptime(ci, "%Y-%m-%d")).days)
            except Exception:
                nights = 1
            label = f"Ref #{r[0]}  Room {r[1]} ({r[2] or 'N/A'})  {r[4]}→{r[5]}  [{r[6]}]"
            res_map[label] = (r, nights)

        sel_res = {"row": None, "nights": 0}

        res_row = ctk.CTkFrame(m, fg_color="transparent")
        res_row.pack(fill="x", padx=24, pady=(0, 6))
        ctk.CTkLabel(res_row, text="Reservation:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(0, 8))
        if res_map:
            res_var.set(list(res_map.keys())[0])
            sel_res["row"]    = res_map[res_var.get()][0]
            sel_res["nights"] = res_map[res_var.get()][1]
        else:
            res_var.set("No reservations found")

        res_menu = ctk.CTkOptionMenu(
            res_row, variable=res_var,
            values=list(res_map.keys()) if res_map else ["No reservations found"],
            width=500, fg_color=C["card"], button_color=C["border"],
            text_color=C["text"])
        res_menu.pack(side="left")

        ctk.CTkFrame(m, height=1, fg_color=C["border"]).pack(fill="x", padx=24, pady=(6, 0))

        # Charges table
        charges_frame = ctk.CTkFrame(m, fg_color=C["surf"],
                                     corner_radius=4, border_width=1, border_color=C["border"])
        charges_frame.pack(fill="both", expand=True, padx=24, pady=8)

        ch_hdr = ctk.CTkFrame(charges_frame, fg_color="transparent")
        ch_hdr.pack(fill="x", padx=14, pady=(8, 0))
        ctk.CTkLabel(ch_hdr, text="ITEMISED CHARGES", font=self._font(11, "bold"),
                     text_color=C["muted"]).pack(side="left")

        cols = ("Category", "Description", "Amount (NGN)", "Added By", "Time")
        ch_tree = ttk.Treeview(charges_frame, columns=cols, show="headings", height=8)
        for col, w in zip(cols, (110, 220, 130, 110, 120)):
            ch_tree.heading(col, text=col.upper(), anchor="w")
            ch_tree.column(col, anchor="w", width=w)
        ch_sb = ttk.Scrollbar(charges_frame, orient="vertical", command=ch_tree.yview)
        ch_tree.configure(yscrollcommand=ch_sb.set)
        ch_tree.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=(4, 10))
        ch_sb.pack(side="right", fill="y", padx=(0, 8), pady=(4, 10))

        # Summary bar
        summary_bar = ctk.CTkFrame(m, fg_color=C["card"],
                                   corner_radius=4, border_width=1, border_color=C["border"])
        summary_bar.pack(fill="x", padx=24, pady=(0, 6))
        sb_inner = ctk.CTkFrame(summary_bar, fg_color="transparent")
        sb_inner.pack(fill="x", padx=16, pady=10)

        room_lbl  = ctk.CTkLabel(sb_inner, text="Room: NGN 0.00",
                                  font=self._font(11), text_color=C["muted"])
        room_lbl.pack(side="left", padx=(0, 24))
        extra_lbl = ctk.CTkLabel(sb_inner, text="Extras: NGN 0.00",
                                  font=self._font(11), text_color=C["muted"])
        extra_lbl.pack(side="left", padx=(0, 24))
        total_lbl = ctk.CTkLabel(sb_inner, text="TOTAL: NGN 0.00",
                                  font=self._font(14, "bold"), text_color=COLOR_ACCENT_GOLD)
        total_lbl.pack(side="right")

        def refresh_charges():
            for i in ch_tree.get_children():
                ch_tree.delete(i)
            r_info = sel_res.get("row")
            res_id = r_info[0] if r_info else None
            extras = self.db.get_extra_charges(guest_id, res_id)
            extra_total = 0.0
            for ex in extras:
                ch_tree.insert("", "end", iid=str(ex[0]),
                               values=(ex[1], ex[2], f"{ex[3]:,.2f}", ex[4], ex[5]))
                extra_total += ex[3]
            # Room charge
            room_charge = 0.0
            if r_info and r_info[3]:
                room_charge = float(r_info[3]) * sel_res["nights"]
            room_lbl.configure(
                text=f"Room ({sel_res['nights']}n × NGN {r_info[3]:,.2f}): NGN {room_charge:,.2f}"
                if r_info and r_info[3] else "Room: NGN 0.00")
            extra_lbl.configure(text=f"Extras: NGN {extra_total:,.2f}")
            grand = room_charge + extra_total
            total_lbl.configure(text=f"TOTAL: NGN {grand:,.2f}")
            return grand

        def on_res_change(*_):
            key = res_var.get()
            if key in res_map:
                sel_res["row"]    = res_map[key][0]
                sel_res["nights"] = res_map[key][1]
            refresh_charges()

        res_var.trace_add("write", on_res_change)

        # Add charge form
        add_frame = ctk.CTkFrame(m, fg_color="transparent")
        add_frame.pack(fill="x", padx=24, pady=(0, 4))

        cat_var = tk.StringVar(value="Food & Beverage")
        cat_menu = ctk.CTkOptionMenu(
            add_frame, variable=cat_var, width=160,
            values=["Food & Beverage", "Parking", "Maintenance", "Laundry",
                    "Room Service", "Minibar", "Telephone", "Spa / Wellness", "Other"],
            fg_color=C["card"], button_color=C["border"], text_color=C["text"])
        cat_menu.pack(side="left", padx=(0, 6))

        desc_e = ctk.CTkEntry(add_frame, placeholder_text="Description", width=220,
                              fg_color=C["card"], border_color=C["border"])
        desc_e.pack(side="left", padx=(0, 6))
        amt_e = ctk.CTkEntry(add_frame, placeholder_text="Amount (NGN)", width=130,
                             fg_color=C["card"], border_color=C["border"])
        amt_e.pack(side="left", padx=(0, 6))

        add_err = ctk.CTkLabel(add_frame, text="", font=self._font(10),
                               text_color=COLOR_DANGER)
        add_err.pack(side="left", padx=(4, 0))

        def add_charge():
            desc = desc_e.get().strip()
            if not desc:
                add_err.configure(text="Description required."); return
            try:
                amt = float(amt_e.get().strip().replace(",", ""))
                if amt <= 0:
                    raise ValueError
            except ValueError:
                add_err.configure(text="Enter a valid positive amount."); return
            r_info = sel_res.get("row")
            res_id = r_info[0] if r_info else None
            if self.db.add_extra_charge(guest_id, res_id, cat_var.get(),
                                        desc, amt, self.current_user):
                self.db.log_activity(self.current_user, "Extra Charge",
                                     f"Guest {guest_id}: {cat_var.get()} NGN {amt:,.2f} — {desc}")
                desc_e.delete(0, "end"); amt_e.delete(0, "end")
                add_err.configure(text="")
                refresh_charges()
            else:
                add_err.configure(text="Failed to add charge.")

        ctk.CTkButton(add_frame, text="+ Add Charge", width=110, height=30,
                      fg_color=COLOR_ACCENT_GOLD, text_color=COLOR_SURFACE_DARK,
                      hover_color="#B8960C", font=self._font(11, "bold"),
                      command=add_charge).pack(side="left", padx=(6, 0))

        def del_charge():
            sel = ch_tree.selection()
            if not sel:
                return
            extra_id = int(sel[0])
            if messagebox.askyesno("Remove Charge", "Remove this charge from the bill?"):
                self.db.delete_extra_charge(extra_id)
                refresh_charges()

        def post_payment():
            grand = refresh_charges()
            if grand <= 0:
                messagebox.showwarning("No Amount", "Total is zero — nothing to post.")
                return
            r_info = sel_res.get("row")
            mwin = self._modal("Post Payment", w=400, h=280)
            ctk.CTkLabel(mwin, text="POST FULL PAYMENT",
                         font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(18, 6))
            ctk.CTkLabel(mwin, text=f"Total Bill: NGN {grand:,.2f}",
                         font=self._font(12), text_color=COLOR_ACCENT_GOLD).pack(pady=(0, 10))
            method_var = tk.StringVar(value="Cash")
            ctk.CTkOptionMenu(mwin, variable=method_var,
                              values=["Cash", "Card", "Bank Transfer"],
                              width=220, fg_color=C["card"],
                              button_color=C["border"], text_color=C["text"]).pack(pady=4)
            perr = ctk.CTkLabel(mwin, text="", font=self._font(10), text_color=COLOR_DANGER)
            perr.pack()

            def confirm_post():
                ok = self.db.add_payment(guest_id, grand, method_var.get())
                if ok:
                    self.db.log_activity(self.current_user, "Payment Added",
                                         f"Guest {guest_id} NGN {grand:,.2f} via {method_var.get()}")
                    mwin.destroy()
                    self.toast(f"Payment of NGN {grand:,.2f} posted", "success")
                    refresh_charges()
                else:
                    perr.configure(text="Payment failed.")

            self._gold_btn(mwin, "Confirm Payment", confirm_post)

        def save_bill():
            grand = refresh_charges()
            r_info = sel_res.get("row")
            hotel = self._hotel_name()
            lines = [
                "=" * 56,
                f"   {hotel.upper()}",
                f"   DETAILED STAY BILL — {guest_name.upper()}",
                "=" * 56,
            ]
            if r_info:
                lines += [
                    f"  Reservation Ref : #{r_info[0]}",
                    f"  Room            : {r_info[1]} ({r_info[2] or 'N/A'})",
                    f"  Check-In        : {r_info[4]}",
                    f"  Check-Out       : {r_info[5]}",
                    f"  Nights          : {sel_res['nights']}",
                    "-" * 56,
                ]
                if r_info[3]:
                    room_ch = float(r_info[3]) * sel_res["nights"]
                    lines.append(f"  Room Charge     : NGN {room_ch:,.2f}"
                                 f"  ({sel_res['nights']} × NGN {r_info[3]:,.2f})")
            lines += ["-" * 56, "  EXTRA CHARGES", "-" * 56]
            extra_total = 0.0
            for i in ch_tree.get_children():
                v = ch_tree.item(i)["values"]
                lines.append(f"  {v[0]:<18} {v[1]:<26} NGN {float(str(v[2]).replace(',', '')):>10,.2f}")
                extra_total += float(str(v[2]).replace(",", ""))
            lines += [
                "=" * 56,
                f"  GRAND TOTAL     : NGN {grand:,.2f}",
                "=" * 56,
                f"  Printed by: {self.current_user}  on {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                "",
            ]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"bill_{guest_name.replace(' ','_')}.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("Bill Saved", f"Bill saved to:\n{path}")

        # Action row buttons
        btn_row = ctk.CTkFrame(m, fg_color="transparent")
        btn_row.pack(fill="x", padx=24, pady=(0, 16))

        def _btn(parent, text, cmd, color=None, tc=None):
            ctk.CTkButton(parent, text=text, width=150, height=34,
                          fg_color=color or C["card"],
                          text_color=tc or C["text"],
                          border_width=1, border_color=C["border"],
                          hover_color=C["surf"],
                          font=self._font(11, "bold"),
                          command=cmd).pack(side="left", padx=(0, 8))

        _btn(btn_row, "Remove Selected",    del_charge,   COLOR_DANGER,       "white")
        _btn(btn_row, "Save Bill as .txt",  save_bill)
        _btn(btn_row, "Post Full Payment",  post_payment, COLOR_ACCENT_GOLD,  COLOR_SURFACE_DARK)

        # Attach right-click delete on charges table
        attach_context_menu(ch_tree, [("Remove Charge", del_charge)])

        refresh_charges()

    # ── Financial Ledger ──────────────────────────────────────────────────────

    def show_payments(self):
        self._current_page = self.show_payments
        self.clear_content()
        self.heading("Financial Ledger",
                     "Track all payments. Revenue by room type, method breakdown, monthly report.")
        C = self._colors()

        ctrl = ctk.CTkFrame(self.content, fg_color="transparent")
        ctrl.pack(fill="x", padx=40, pady=(0, 8))

        # Payment method mini-bar (always shown)
        method_frame = ctk.CTkFrame(self.content, fg_color=C["card"],
                                    corner_radius=6, border_width=1, border_color=C["border"])
        method_frame.pack(fill="x", padx=40, pady=(0, 8))
        method_inner = ctk.CTkFrame(method_frame, fg_color="transparent")
        method_inner.pack(fill="x", padx=18, pady=10)
        ctk.CTkLabel(method_inner, text="PAYMENT METHOD BREAKDOWN",
                     font=self._font(10, "bold"), text_color=C["muted"]).pack(side="left", padx=(0, 20))

        totals = self.db.get_payment_method_totals()
        grand = sum(totals.values()) or 1
        method_colors = {"Cash": COLOR_SUCCESS, "Card": "#5AC8FA", "Bank Transfer": COLOR_ACCENT_GOLD}
        for method, color in method_colors.items():
            amt = totals.get(method, 0)
            pct = int(amt / grand * 100)
            mf = ctk.CTkFrame(method_inner, fg_color="transparent")
            mf.pack(side="left", padx=10)
            ctk.CTkLabel(mf, text=method, font=self._font(9, "bold"),
                         text_color=color).pack()
            bar_bg = ctk.CTkFrame(mf, fg_color=C["bg"], width=80, height=10, corner_radius=5)
            bar_bg.pack()
            bar_bg.pack_propagate(False)
            if pct > 0:
                bar_fill = ctk.CTkFrame(bar_bg, fg_color=color,
                                        width=max(4, int(80 * pct / 100)), height=10, corner_radius=5)
                bar_fill.place(x=0, y=0)
            ctk.CTkLabel(mf, text=f"NGN {amt:,.0f} ({pct}%)", font=self._font(8),
                         text_color=C["muted"]).pack()

        tf = ctk.CTkFrame(self.content, fg_color=C["surf"],
                          corner_radius=4, border_width=1, border_color=C["border"])
        tf.pack(fill="both", expand=True, padx=40, pady=(0, 20))

        tb = ctk.CTkFrame(tf, fg_color="transparent")
        tb.pack(fill="x", padx=15, pady=(8, 0))

        sv = tk.StringVar()
        ctk.CTkLabel(tb, text="Search:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(0, 6))
        ctk.CTkEntry(tb, textvariable=sv, placeholder_text="Guest, method...",
                     width=160, height=30, fg_color=C["card"],
                     border_color=C["border"]).pack(side="left")
        ctk.CTkLabel(tb, text="From:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(10, 4))
        from_e = ctk.CTkEntry(tb, placeholder_text="YYYY-MM-DD", width=110, height=30,
                              fg_color=C["card"], border_color=C["border"])
        from_e.pack(side="left")
        ctk.CTkLabel(tb, text="To:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(8, 4))
        to_e = ctk.CTkEntry(tb, placeholder_text="YYYY-MM-DD", width=110, height=30,
                            fg_color=C["card"], border_color=C["border"])
        to_e.pack(side="left")

        columns = ("ID", "Guest", "Amount (NGN)", "Method", "Date")
        tree = self._scrolled_tree(tf, columns,
                                   {"ID": 55, "Guest": 200, "Amount (NGN)": 150,
                                    "Method": 110, "Date": 170})
        self._export_btn(tb, tree, list(columns), "payments.csv")

        rev_lbl = ctk.CTkLabel(tf, text="", font=self._font(11, "bold"),
                               text_color=COLOR_ACCENT_GOLD)
        rev_lbl.pack(anchor="e", padx=20, pady=(0, 6))

        def reload(*_):
            q  = sv.get().lower()
            fd = from_e.get().strip() or None
            td = to_e.get().strip() or None
            total = 0.0
            for i in tree.get_children():
                tree.delete(i)
            for r in self.db.get_payments(fd, td):
                row = (r[0], r[1], f"NGN {r[2]:,.2f}", r[3].upper(), r[4])
                if q and not any(q in str(v).lower() for v in row):
                    continue
                tree.insert("", "end", values=row)
                total += r[2]
            rev_lbl.configure(text=f"Total shown:  NGN {total:,.2f}")

        sv.trace_add("write", reload)
        ctk.CTkButton(tb, text="Apply Filter", width=100, height=30,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=reload).pack(side="left", padx=8)

        ctk.CTkButton(ctrl, text="+ Post Payment", width=150, height=32,
                      fg_color=COLOR_ACCENT_GOLD, text_color=COLOR_SURFACE_DARK,
                      hover_color="#B8972F", font=self._font(11, "bold"),
                      command=lambda: self.open_payment_modal(reload)).pack(side="right")

        ctk.CTkButton(ctrl, text="Monthly Report", width=140, height=32,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=self.open_monthly_report_modal).pack(side="right", padx=8)

        ctk.CTkButton(ctrl, text="Revenue by Room Type", width=160, height=32,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=self.open_revenue_by_room_type).pack(side="right", padx=8)

        def get_sel():
            sel = tree.selection()
            return tree.item(sel[0])["values"] if sel else None

        def print_receipt():
            vals = get_sel()
            if not vals:
                return
            hotel = self._hotel_name()
            lines = [
                "=" * 52,
                f"   {hotel.upper()} — PAYMENT RECEIPT",
                "=" * 52,
                f"  Receipt #    : {vals[0]}",
                f"  Guest        : {vals[1]}",
                f"  Amount       : {vals[2]}",
                f"  Method       : {vals[3]}",
                f"  Date         : {vals[4]}",
                "-" * 52,
                f"  Printed by   : {self.current_user}",
                f"  Printed on   : {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                "=" * 52,
                "",
            ]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"receipt_payment_{vals[0]}.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("Receipt Saved", f"Saved to:\n{path}")

        def del_payment():
            vals = get_sel()
            if vals and messagebox.askyesno("Delete Payment", f"Delete payment #{vals[0]}?"):
                if self.db.delete_payment(vals[0]):
                    self.db.log_activity(self.current_user, "Payment Deleted",
                                         f"Payment {vals[0]} removed.")
                    reload()

        ctx_items = [("⬇ Print Receipt", print_receipt)]
        if self._is_admin():
            ctx_items += [("---", None), ("Delete Payment", del_payment)]
        attach_context_menu(tree, ctx_items)
        reload()

    def open_monthly_report_modal(self):
        C = self._colors()
        m = self._modal("Monthly Revenue Report", w=420, h=280)
        ctk.CTkLabel(m, text="EXPORT MONTHLY REVENUE REPORT",
                     font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(22, 10))
        now = datetime.now()
        yr_e = self._field(m, "Year  (e.g. 2025)")
        yr_e.insert(0, str(now.year))
        mo_e = self._field(m, "Month  (1-12)")
        mo_e.insert(0, str(now.month))
        er = self._err_label(m)

        def generate():
            try:
                y = int(yr_e.get().strip())
                mo = int(mo_e.get().strip())
                if not (1 <= mo <= 12):
                    raise ValueError
            except ValueError:
                er.configure(text="Enter valid year and month (1-12)."); return
            rows = self.db.get_monthly_revenue_report(y, mo)
            import calendar
            month_name = calendar.month_name[mo]
            hotel = self._hotel_name()
            lines = [
                "=" * 60,
                f"   {hotel.upper()} — MONTHLY REVENUE REPORT",
                f"   Period:    {month_name} {y}",
                f"   Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                f"   By:        {self.current_user}",
                "=" * 60,
                f"  {'ID':<6} {'Guest':<28} {'Amount':>14} {'Method':<16} Date",
                "-" * 60,
            ]
            total = 0.0
            for r in rows:
                lines.append(f"  {r[0]:<6} {r[1]:<28} NGN {r[2]:>10,.2f}  {r[3]:<14} {r[4]}")
                total += r[2]
            lines += ["-" * 60, f"  TOTAL REVENUE:  NGN {total:,.2f}", "=" * 60, ""]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"Revenue_{month_name}_{y}.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                self.db.log_activity(self.current_user, "Monthly Report Generated",
                                     f"{month_name} {y}")
                m.destroy()
                messagebox.showinfo("Report Saved", f"Saved to:\n{path}")
                self.toast(f"{month_name} {y} revenue report exported", "success")

        self._gold_btn(m, "Export Report", generate)

    def open_revenue_by_room_type(self):
        C = self._colors()
        m = self._modal("Revenue by Room Type", w=560, h=440)
        ctk.CTkLabel(m, text="REVENUE BY ROOM TYPE",
                     font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(22, 10))

        data = self.db.get_revenue_by_room_type()
        if not data:
            ctk.CTkLabel(m, text="No payment data available.",
                         font=self._font(11), text_color=C["muted"]).pack(pady=30)
            return

        grand_total = sum(r[1] for r in data) or 1
        canvas_bg = COLOR_CARD_DARK if self._is_dark() else COLOR_CARD_LIGHT
        cv = tk.Canvas(m, bg=canvas_bg, highlightthickness=0, height=200)
        cv.pack(fill="x", padx=20, pady=10)

        def draw(event=None):
            cv.delete("all")
            w = cv.winfo_width(); h = cv.winfo_height()
            if w < 10 or h < 10:
                return
            n = len(data)
            pad_l, pad_r, pad_t, pad_b = 120, 20, 20, 20
            chart_w = w - pad_l - pad_r
            chart_h = h - pad_t - pad_b
            bar_h_max = chart_h / n * 0.7
            colors = [COLOR_ACCENT_GOLD, COLOR_SUCCESS, "#5AC8FA", "#AF7AC5", COLOR_WARN]
            muted = COLOR_MUTED_DARK if self._is_dark() else COLOR_MUTED_LIGHT
            text_col = COLOR_TEXT_DARK if self._is_dark() else COLOR_TEXT_LIGHT
            for i, (rtype, amt) in enumerate(data):
                y0 = pad_t + i * (chart_h / n)
                bar_w = (amt / grand_total) * chart_w
                bh = min(bar_h_max, chart_h / n - 4)
                y_c = y0 + (chart_h / n - bh) / 2
                col = colors[i % len(colors)]
                cv.create_rectangle(pad_l, y_c, pad_l + bar_w, y_c + bh,
                                    fill=col, outline="", width=0)
                cv.create_text(pad_l - 8, y_c + bh / 2, text=rtype,
                               anchor="e", font=("Helvetica", 9), fill=muted)
                cv.create_text(pad_l + bar_w + 6, y_c + bh / 2,
                               text=f"NGN {amt:,.0f}", anchor="w",
                               font=("Helvetica", 9, "bold"), fill=text_col)

        cv.bind("<Configure>", draw)
        self.after(100, draw)

        for rtype, amt in data:
            pct = int(amt / grand_total * 100)
            row = ctk.CTkFrame(m, fg_color="transparent")
            row.pack(fill="x", padx=24, pady=2)
            ctk.CTkLabel(row, text=rtype, font=self._font(11),
                         text_color=C["text"], width=200, anchor="w").pack(side="left")
            ctk.CTkLabel(row, text=f"NGN {amt:,.2f}  ({pct}%)", font=self._font(11, "bold"),
                         text_color=COLOR_ACCENT_GOLD, anchor="w").pack(side="left")

    def open_payment_modal(self, reload_cb):
        C = self._colors()
        m = self._modal("Post Payment", w=420, h=400)
        ctk.CTkLabel(m, text="POST PAYMENT", font=self._font(13, "bold"),
                     text_color=C["text"]).pack(pady=(22, 10))
        guests = self.db.get_guests()
        g_opts = [f"{g[0]} • {g[1]} {g[2]}" for g in guests] if guests else ["No guests found"]
        g_box  = self._combo(m, g_opts)
        amt    = self._field(m, "Amount (NGN)")
        method = self._combo(m, ["Cash", "Card", "Bank Transfer"])
        err    = self._err_label(m)

        def save():
            if g_opts[0] == "No guests found":
                err.configure(text="Add a guest first."); return
            if not amt.get().strip():
                err.configure(text="Amount required."); return
            try:
                amount = float(amt.get().replace(",", "").strip())
                if amount <= 0:
                    err.configure(text="Amount must be > 0."); return
            except ValueError:
                err.configure(text="Amount must be a number."); return
            gid = int(g_box.get().split(" • ")[0])
            if self.db.add_payment(gid, amount, method.get()):
                self.db.log_activity(self.current_user, "Payment Posted",
                                     f"NGN {amount} for guest {gid}.")
                m.destroy(); reload_cb()
                self.toast(f"Payment of NGN {amount:,.0f} posted", "success")
            else:
                err.configure(text="Failed to post payment.")

        self._gold_btn(m, "Confirm Payment", save)

    # ── Forensic Audit Logs ───────────────────────────────────────────────────

    def show_activity_logs(self):
        self._current_page = self.show_activity_logs
        self.clear_content()
        self.heading("Forensic Audit Logs",
                     "Immutable record of all system events and actions.")
        C = self._colors()

        tf = ctk.CTkFrame(self.content, fg_color=C["surf"],
                          corner_radius=4, border_width=1, border_color=C["border"])
        tf.pack(fill="both", expand=True, padx=40, pady=(0, 20))

        tb = ctk.CTkFrame(tf, fg_color="transparent")
        tb.pack(fill="x", padx=15, pady=(8, 0))
        sv = tk.StringVar()
        ctk.CTkLabel(tb, text="Search:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(0, 6))
        ctk.CTkEntry(tb, textvariable=sv, placeholder_text="Action, operator, details...",
                     width=300, height=30, fg_color=C["card"],
                     border_color=C["border"]).pack(side="left")

        # Filter by action type
        action_var = tk.StringVar(value="All")
        action_menu = ctk.CTkOptionMenu(
            tb, variable=action_var, width=160,
            values=["All", "Sign In", "Sign Out", "Guest Added", "Guest Deleted",
                    "Room Status Changed", "Checkout", "Reservation Cancelled",
                    "Bulk Status Change", "Payment Added", "Extra Charge"],
            fg_color=C["card"], button_color=C["border"],
            text_color=C["text"])
        action_menu.pack(side="left", padx=(10, 0))

        columns = ("Timestamp", "Operator", "Action", "Details")
        tree = self._scrolled_tree(tf, columns,
                                   {"Timestamp": 160, "Operator": 120,
                                    "Action": 180, "Details": 350})
        self._export_btn(tb, tree, list(columns), "audit_logs.csv")

        def reload(*_):
            q = sv.get().lower()
            act_filter = action_var.get()
            for i in tree.get_children():
                tree.delete(i)
            for r in self.db.get_activity_logs():
                if act_filter != "All" and r[2] != act_filter:
                    continue
                if q == "" or any(q in str(v).lower() for v in r):
                    tree.insert("", "end", values=r)

        sv.trace_add("write", reload)
        action_var.trace_add("write", reload)
        reload()

    # ── Night Audit ───────────────────────────────────────────────────────────

    def show_night_audit(self):
        self._current_page = self.show_night_audit
        self.clear_content()
        today = datetime.now().strftime("%Y-%m-%d")
        self.heading("Night Audit",
                     f"End-of-day summary report  —  {datetime.now().strftime('%A, %d %B %Y')}")
        C = self._colors()

        top = ctk.CTkFrame(self.content, fg_color="transparent")
        top.pack(fill="x", padx=40, pady=(0, 14))
        ctk.CTkLabel(top, text="Audit Date:", font=self._font(11),
                     text_color=C["muted"]).pack(side="left", padx=(0, 8))
        date_var = tk.StringVar(value=today)
        ctk.CTkEntry(top, textvariable=date_var, width=130, height=32,
                     fg_color=C["card"], border_color=C["border"]).pack(side="left")

        # Reminder banner
        if not self.db.is_audit_saved_today():
            reminder = ctk.CTkFrame(self.content, fg_color=COLOR_WARN,
                                    corner_radius=6)
            reminder.pack(fill="x", padx=40, pady=(0, 8))
            ctk.CTkLabel(reminder, text="⚠  Tonight's night audit report has not been saved yet.",
                         font=self._font(11, "bold"), text_color="white").pack(pady=8)

        scroll = ctk.CTkScrollableFrame(self.content, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=40, pady=(0, 10))
        rendered = {"frame": None}

        def render(date_str):
            if rendered["frame"]:
                rendered["frame"].destroy()
            body = ctk.CTkFrame(scroll, fg_color="transparent")
            body.pack(fill="both", expand=True)
            rendered["frame"] = body
            data = self.db.get_night_audit_data(date_str)

            cards_row = ctk.CTkFrame(body, fg_color="transparent")
            cards_row.pack(fill="x", pady=(0, 14))

            def stat_card(parent, label, value, color):
                card = ctk.CTkFrame(parent, fg_color=C["card"],
                                    corner_radius=6, border_width=1, border_color=C["border"],
                                    height=110)
                card.pack(side="left", expand=True, fill="both", padx=5)
                card.pack_propagate(False)
                inner = ctk.CTkFrame(card, fg_color="transparent")
                inner.pack(fill="both", expand=True, padx=16, pady=14)
                ctk.CTkLabel(inner, text=label, font=self._font(10, "bold"),
                             text_color=C["muted"], anchor="w").pack(fill="x")
                ctk.CTkLabel(inner, text=str(value), font=self._font(22, "bold"),
                             text_color=color, anchor="w").pack(fill="x", pady=(8, 0))

            occ_pct = f"{int(data['occupied']/data['total']*100)}%" if data["total"] else "0%"
            stat_card(cards_row, "TOTAL ROOMS",    data["total"],     C["text"])
            stat_card(cards_row, "OCCUPIED",       data["occupied"],  COLOR_ACCENT_GOLD)
            stat_card(cards_row, "AVAILABLE",      data["available"], COLOR_SUCCESS)
            stat_card(cards_row, "MAINTENANCE",    data["maintenance"], COLOR_DANGER)
            stat_card(cards_row, "NEEDS CLEANING", data["cleaning"],  "#5AC8FA")
            stat_card(cards_row, "OCCUPANCY RATE", occ_pct,           COLOR_ACCENT_GOLD)
            stat_card(cards_row, "TODAY'S REVENUE", f"NGN {data['revenue']:,.0f}", COLOR_SUCCESS)

            # 30-day occupancy trend chart
            chart_frame = ctk.CTkFrame(body, fg_color=C["card"],
                                       corner_radius=6, border_width=1, border_color=C["border"])
            chart_frame.pack(fill="x", pady=(0, 12))
            ctk.CTkLabel(chart_frame, text="30-DAY OCCUPANCY TREND (%)",
                         font=self._font(11, "bold"), text_color=C["muted"]).pack(
                         anchor="w", padx=20, pady=(12, 0))
            canvas_bg = COLOR_CARD_DARK if self._is_dark() else COLOR_CARD_LIGHT
            occ_cv = tk.Canvas(chart_frame, bg=canvas_bg, highlightthickness=0, height=100)
            occ_cv.pack(fill="x", padx=20, pady=(6, 12))
            hist30 = self.db.get_occupancy_history_30()

            def draw_30(event=None):
                occ_cv.delete("all")
                w = occ_cv.winfo_width(); h = occ_cv.winfo_height()
                if w < 10 or h < 10 or not hist30:
                    return
                pad_l, pad_r, pad_t, pad_b = 30, 10, 10, 18
                chart_w = w - pad_l - pad_r
                chart_h = h - pad_t - pad_b
                step = chart_w / max(len(hist30) - 1, 1)
                muted = COLOR_MUTED_DARK if self._is_dark() else COLOR_MUTED_LIGHT
                # draw line
                points = []
                for i, (label, pct) in enumerate(hist30):
                    x = pad_l + i * step
                    y = pad_t + chart_h - (pct / 100) * chart_h
                    points.append((x, y))
                for i in range(len(points) - 1):
                    occ_cv.create_line(points[i][0], points[i][1],
                                       points[i+1][0], points[i+1][1],
                                       fill=COLOR_ACCENT_GOLD, width=2)
                # labels
                for i in range(0, len(hist30), 5):
                    x = pad_l + i * step
                    occ_cv.create_text(x, h - 4, text=hist30[i][0],
                                       font=("Helvetica", 6), fill=muted, anchor="s")

            occ_cv.bind("<Configure>", draw_30)
            self.after(100, draw_30)

            def section(title, badge, badge_color, rows, col_labels):
                sec = ctk.CTkFrame(body, fg_color=C["card"],
                                   corner_radius=6, border_width=1, border_color=C["border"])
                sec.pack(fill="x", pady=(0, 10))
                hrow = ctk.CTkFrame(sec, fg_color="transparent")
                hrow.pack(fill="x", padx=18, pady=(12, 6))
                ctk.CTkLabel(hrow, text=title, font=self._font(13, "bold"),
                             text_color=C["text"]).pack(side="left")
                ctk.CTkLabel(hrow, text=f"  {badge}", font=self._font(11, "bold"),
                             text_color=badge_color).pack(side="left", padx=(10, 0))
                if rows:
                    hdr = ctk.CTkFrame(sec, fg_color=C["bg"])
                    hdr.pack(fill="x", padx=18, pady=(0, 4))
                    for lbl in col_labels:
                        ctk.CTkLabel(hdr, text=lbl, font=self._font(10, "bold"),
                                     text_color=C["muted"]).pack(side="left", padx=12, pady=4)
                    for r in rows:
                        rw = ctk.CTkFrame(sec, fg_color="transparent")
                        rw.pack(fill="x", padx=18, pady=2)
                        ctk.CTkFrame(rw, width=3, fg_color=badge_color,
                                     corner_radius=2).pack(side="left", fill="y", padx=(0, 10))
                        for val in r:
                            ctk.CTkLabel(rw, text=str(val), font=self._font(11),
                                         text_color=C["text"]).pack(side="left", padx=10)
                else:
                    ctk.CTkLabel(sec, text="No records for this date.",
                                 font=self._font(11), text_color=C["muted"]).pack(
                                 anchor="w", padx=18, pady=(0, 10))
                ctk.CTkFrame(sec, height=10, fg_color="transparent").pack()

            section("CHECK-INS TODAY",   f"{len(data['checkins'])} guest(s)",
                    COLOR_SUCCESS,       data["checkins"],
                    ["Guest", "Room", "Check-In", "Check-Out"])
            section("CHECK-OUTS TODAY",  f"{len(data['checkouts'])} guest(s)",
                    COLOR_ACCENT_GOLD,   data["checkouts"],
                    ["Guest", "Room", "Check-Out"])
            section("CANCELLATIONS",     f"{len(data['cancels'])} booking(s)",
                    COLOR_DANGER,        data["cancels"],
                    ["Guest", "Room"])
            section("PAYMENTS RECEIVED", f"NGN {data['revenue']:,.2f}",
                    COLOR_SUCCESS,
                    [(p[0], f"NGN {p[1]:,.2f}", p[2].upper(), p[3]) for p in data["payments"]],
                    ["Guest", "Amount", "Method", "Time"])

        render(today)
        ctk.CTkButton(top, text="Load Date", width=100, height=32,
                      fg_color=C["card"], text_color=C["text"],
                      border_width=1, border_color=C["border"],
                      command=lambda: render(date_var.get().strip())).pack(side="left", padx=8)

        def save_report():
            date_str = date_var.get().strip()
            data = self.db.get_night_audit_data(date_str)
            occ_pct = f"{int(data['occupied']/data['total']*100)}%" if data["total"] else "0%"
            hotel = self._hotel_name()
            lines = [
                "=" * 60, f"   {hotel.upper()} — NIGHT AUDIT REPORT",
                f"   Date:      {date_str}",
                f"   Printed:   {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                f"   Operator:  {self.current_user}", "=" * 60, "",
                "ROOM SNAPSHOT", "-" * 60,
                f"  Total Rooms    : {data['total']}",
                f"  Occupied       : {data['occupied']}",
                f"  Available      : {data['available']}",
                f"  Maintenance    : {data['maintenance']}",
                f"  Needs Cleaning : {data['cleaning']}",
                f"  Occupancy Rate : {occ_pct}", "",
                "CHECK-INS TODAY", "-" * 60,
            ]
            for r in data["checkins"] or [("  No check-ins.",)]:
                lines.append("  " + "  ".join(str(x) for x in r))
            lines += ["", "CHECK-OUTS TODAY", "-" * 60]
            for r in data["checkouts"] or [("  No check-outs.",)]:
                lines.append("  " + "  ".join(str(x) for x in r))
            lines += ["", "CANCELLATIONS", "-" * 60]
            for r in data["cancels"] or [("  No cancellations.",)]:
                lines.append("  " + "  ".join(str(x) for x in r))
            lines += ["", "PAYMENTS RECEIVED", "-" * 60]
            for p in data["payments"] or []:
                lines.append(f"  {p[0]:<28} NGN {p[1]:>12,.2f}  {p[2].upper():<16} {p[3]}")
            if not data["payments"]:
                lines.append("  No payments.")
            lines += ["", "-" * 60, f"  TOTAL REVENUE TODAY:  NGN {data['revenue']:,.2f}",
                      "=" * 60, ""]
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", filetypes=[("Text files", "*.txt")],
                initialfile=f"Night_Audit_{date_str}.txt")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                self.db.mark_audit_saved(date_str)
                self.db.log_activity(self.current_user, "Night Audit Generated",
                                     f"Report for {date_str}")
                messagebox.showinfo("Report Saved", f"Saved to:\n{path}")
                self.toast("Night audit report saved", "success")

        ctk.CTkButton(top, text="⬇ Save Report", width=130, height=32,
                      fg_color=COLOR_ACCENT_GOLD, text_color=COLOR_SURFACE_DARK,
                      hover_color="#B8972F", font=self._font(11, "bold"),
                      command=save_report).pack(side="right")

    # ── Control Preferences ───────────────────────────────────────────────────

    def show_settings(self):
        self._current_page = self.show_settings
        self.clear_content()
        self.heading("Control Preferences",
                     "Security, user management, backup, and system configuration.")
        C = self._colors()

        outer = ctk.CTkFrame(self.content, fg_color=C["card"],
                             corner_radius=6, border_width=1, border_color=C["border"])
        outer.pack(fill="both", expand=True, padx=40, pady=(0, 20))

        tab_strip = ctk.CTkFrame(outer, fg_color=C["bg"], height=44, corner_radius=0)
        tab_strip.pack(fill="x")
        tab_strip.pack_propagate(False)

        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True)

        tabs = ["Security"]
        if self._is_admin():
            tabs.append("User Management")
        tabs += ["System", "Backup & Restore", "Documentation", "Build Info"]

        tab_frames = {t: ctk.CTkFrame(body, fg_color="transparent") for t in tabs}
        tab_btns   = []

        def show_tab(name):
            for f in tab_frames.values():
                f.pack_forget()
            tab_frames[name].pack(fill="both", expand=True, padx=28, pady=18)
            for b, lbl in tab_btns:
                b.configure(fg_color=C["card"]       if lbl == name else "transparent",
                            text_color=COLOR_ACCENT_GOLD if lbl == name else C["muted"])

        for lbl in tabs:
            b = ctk.CTkButton(tab_strip, text=lbl, width=130, height=44,
                              fg_color="transparent", text_color=C["muted"],
                              hover_color=C["card"], corner_radius=0,
                              font=self._font(12),
                              command=lambda n=lbl: show_tab(n))
            b.pack(side="left")
            tab_btns.append((b, lbl))

        # ── Security ──────────────────────────────────────────────────────────
        t = tab_frames["Security"]
        sec_scroll = ctk.CTkScrollableFrame(t, fg_color="transparent")
        sec_scroll.pack(fill="both", expand=True)

        ctk.CTkLabel(sec_scroll, text="CHANGE PASSWORD", font=self._font(13, "bold"),
                     text_color=C["text"]).pack(anchor="w", pady=(4, 8))
        cur_p = ctk.CTkEntry(sec_scroll, placeholder_text="Current Password", show="*", width=360,
                             fg_color=C["surf"], border_color=C["border"])
        cur_p.pack(anchor="w", pady=5)
        new_p = ctk.CTkEntry(sec_scroll, placeholder_text="New Password  (min. 6 chars)", show="*",
                             width=360, fg_color=C["surf"], border_color=C["border"])
        new_p.pack(anchor="w", pady=5)

        # Password strength meter
        strength_lbl = ctk.CTkLabel(sec_scroll, text="", font=self._font(10, "bold"))
        strength_lbl.pack(anchor="w")

        def update_strength(*_):
            pw = new_p.get()
            if not pw:
                strength_lbl.configure(text="", text_color=C["muted"]); return
            score = 0
            if len(pw) >= 8: score += 1
            if any(c.isupper() for c in pw): score += 1
            if any(c.isdigit() for c in pw): score += 1
            if any(c in "!@#$%^&*()_+-=[]{}|;':\",./<>?" for c in pw): score += 1
            labels = {0: ("Weak",   COLOR_DANGER),
                      1: ("Weak",   COLOR_DANGER),
                      2: ("Fair",   COLOR_WARN),
                      3: ("Strong", COLOR_SUCCESS),
                      4: ("Strong", COLOR_SUCCESS)}
            lbl, col = labels[score]
            strength_lbl.configure(text=f"Strength: {lbl}", text_color=col)

        new_p.bind("<KeyRelease>", update_strength)

        con_p = ctk.CTkEntry(sec_scroll, placeholder_text="Confirm New Password", show="*", width=360,
                             fg_color=C["surf"], border_color=C["border"])
        con_p.pack(anchor="w", pady=5)
        ps_lbl = ctk.CTkLabel(sec_scroll, text="", font=self._font(11),
                              text_color=COLOR_DANGER, wraplength=380)
        ps_lbl.pack(anchor="w", pady=(4, 0))

        def change_pass():
            cur = cur_p.get(); new = new_p.get(); con = con_p.get()
            if not cur:
                ps_lbl.configure(text="Current password required.", text_color=COLOR_DANGER); return
            if not self.db.verify_credentials(self.current_user, cur):
                ps_lbl.configure(text="Current password incorrect.", text_color=COLOR_DANGER); return
            if len(new.strip()) < 6:
                ps_lbl.configure(text="Min. 6 characters required.", text_color=COLOR_DANGER); return
            if new != con:
                ps_lbl.configure(text="Passwords do not match.", text_color=COLOR_DANGER); return
            if self.db.update_password(self.current_user, new):
                self.db.log_activity(self.current_user, "Password Changed", "Password updated.")
                ps_lbl.configure(text="Password updated successfully.", text_color=COLOR_SUCCESS)
                for e in (cur_p, new_p, con_p):
                    e.delete(0, "end")
                strength_lbl.configure(text="")
            else:
                ps_lbl.configure(text="Failed. Try again.", text_color=COLOR_DANGER)

        ctk.CTkButton(sec_scroll, text="Update Password", fg_color=COLOR_ACCENT_GOLD,
                      text_color=COLOR_SURFACE_DARK, hover_color="#B8972F",
                      font=self._font(12, "bold"), width=360,
                      command=change_pass).pack(anchor="w", pady=12)

        ctk.CTkFrame(sec_scroll, height=1, fg_color=C["border"]).pack(fill="x", pady=(8, 12))
        ctk.CTkLabel(sec_scroll, text="INTERFACE THEME", font=self._font(13, "bold"),
                     text_color=C["text"]).pack(anchor="w", pady=(0, 8))

        def toggle_theme():
            ctk.set_appearance_mode("Light" if self._is_dark() else "Dark")
            self.update_style_theme()
            self.load_main_application()
            self.show_settings()

        ctk.CTkButton(sec_scroll, text="Toggle Dark / Light Mode",
                      fg_color="transparent", border_width=1, border_color=C["border"],
                      text_color=C["text"], width=360, command=toggle_theme).pack(anchor="w")

        # ── User Management (admin only) ──────────────────────────────────────
        if self._is_admin():
            ut = tab_frames["User Management"]
            ctk.CTkLabel(ut, text="SYSTEM USERS", font=self._font(13, "bold"),
                         text_color=C["text"]).pack(anchor="w", pady=(4, 8))
            utf = ctk.CTkFrame(ut, fg_color=C["surf"],
                               corner_radius=4, border_width=1, border_color=C["border"])
            utf.pack(fill="x", pady=(0, 12))
            u_cols = ("Username", "Role")
            u_tree = ttk.Treeview(utf, columns=u_cols, show="headings", height=6)
            for col in u_cols:
                u_tree.heading(col, text=col.upper(), anchor="w")
                u_tree.column(col, anchor="w", width=200)
            u_tree.pack(fill="x", padx=10, pady=10)

            def reload_users():
                for i in u_tree.get_children():
                    u_tree.delete(i)
                for row in self.db.get_users():
                    u_tree.insert("", "end", values=row)

            reload_users()

            ctk.CTkFrame(ut, height=1, fg_color=C["border"]).pack(fill="x", pady=8)
            ctk.CTkLabel(ut, text="ADD USER", font=self._font(12, "bold"),
                         text_color=C["text"]).pack(anchor="w", pady=(4, 8))
            urow = ctk.CTkFrame(ut, fg_color="transparent")
            urow.pack(fill="x")
            un_e = ctk.CTkEntry(urow, placeholder_text="Username", width=180,
                                fg_color=C["surf"], border_color=C["border"])
            un_e.pack(side="left", padx=(0, 8))
            up_e = ctk.CTkEntry(urow, placeholder_text="Password", show="*", width=180,
                                fg_color=C["surf"], border_color=C["border"])
            up_e.pack(side="left", padx=(0, 8))
            ur_cb = ctk.CTkComboBox(urow, values=["admin", "receptionist"], width=140,
                                    fg_color=C["surf"], border_color=C["border"])
            ur_cb.set("receptionist")
            ur_cb.pack(side="left", padx=(0, 8))
            u_err = ctk.CTkLabel(ut, text="", font=self._font(11), text_color=COLOR_DANGER)
            u_err.pack(anchor="w", pady=(4, 0))

            def add_user():
                if not un_e.get().strip() or not up_e.get():
                    u_err.configure(text="Username and password required."); return
                if len(up_e.get()) < 6:
                    u_err.configure(text="Password must be at least 6 characters."); return
                if self.db.add_user(un_e.get().strip(), up_e.get(), ur_cb.get()):
                    self.db.log_activity(self.current_user, "User Added",
                                         f"Created {ur_cb.get()} '{un_e.get().strip()}'")
                    un_e.delete(0, "end"); up_e.delete(0, "end"); u_err.configure(text="")
                    reload_users()
                else:
                    u_err.configure(text="Username already exists.")

            ctk.CTkButton(ut, text="Add User", fg_color=COLOR_ACCENT_GOLD,
                          text_color=COLOR_SURFACE_DARK, hover_color="#B8972F",
                          font=self._font(11, "bold"), width=180,
                          command=add_user).pack(anchor="w", pady=10)

            def reset_password():
                sel = u_tree.selection()
                if not sel: return
                target = u_tree.item(sel[0])["values"][0]
                m = self._modal(f"Reset Password — {target}", w=420, h=340)
                ctk.CTkLabel(m, text=f"RESET PASSWORD FOR  {target.upper()}",
                             font=self._font(13, "bold"), text_color=C["text"]).pack(pady=(25, 12))
                np = ctk.CTkEntry(m, placeholder_text="New Password  (min. 6 characters)",
                                  show="*", width=340, fg_color=C["card"], border_color=C["border"])
                np.pack(pady=8)
                cp = ctk.CTkEntry(m, placeholder_text="Confirm New Password",
                                  show="*", width=340, fg_color=C["card"], border_color=C["border"])
                cp.pack(pady=8)
                er = ctk.CTkLabel(m, text="", font=self._font(11),
                                  text_color=COLOR_DANGER, wraplength=340)
                er.pack(pady=(4, 0))

                def do_reset():
                    new = np.get(); con = cp.get()
                    if len(new.strip()) < 6:
                        er.configure(text="Min. 6 characters required."); return
                    if new != con:
                        er.configure(text="Passwords do not match."); return
                    if self.db.update_password(target, new):
                        self.db.log_activity(self.current_user, "Password Reset",
                                             f"Admin reset password for '{target}'.")
                        m.destroy()
                        messagebox.showinfo("Done", f"Password for '{target}' has been reset.")
                    else:
                        er.configure(text="Reset failed. Try again.")

                ctk.CTkButton(m, text="Reset Password", fg_color=COLOR_ACCENT_GOLD,
                              text_color=COLOR_SURFACE_DARK, hover_color="#B8972F",
                              font=self._font(12, "bold"), width=340,
                              command=do_reset).pack(pady=16)

            def del_user():
                sel = u_tree.selection()
                if not sel: return
                vals = u_tree.item(sel[0])["values"]
                if vals[0] == self.current_user:
                    messagebox.showwarning("Cannot Delete",
                                           "You cannot delete your own account."); return
                if messagebox.askyesno("Delete User", f"Delete user '{vals[0]}'?"):
                    if self.db.delete_user(vals[0]):
                        self.db.log_activity(self.current_user, "User Deleted",
                                             f"Removed user '{vals[0]}'")
                        reload_users()

            attach_context_menu(u_tree, [
                ("Reset Password", reset_password),
                ("---", None),
                ("Delete User", del_user),
            ])

        # ── System Settings ───────────────────────────────────────────────────
        st = tab_frames["System"]
        st_scroll = ctk.CTkScrollableFrame(st, fg_color="transparent")
        st_scroll.pack(fill="both", expand=True)

        ctk.CTkLabel(st_scroll, text="SYSTEM CONFIGURATION", font=self._font(13, "bold"),
                     text_color=C["text"]).pack(anchor="w", pady=(4, 8))

        def setting_row(parent, label, key, default, width=200):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", pady=4)
            ctk.CTkLabel(row, text=label, font=self._font(11),
                         text_color=C["text"], width=260, anchor="w").pack(side="left")
            e = ctk.CTkEntry(row, width=width, fg_color=C["surf"], border_color=C["border"])
            e.insert(0, self.db.get_setting(key, default))
            e.pack(side="left", padx=8)
            return e

        if self._is_admin():
            hotel_e = setting_row(st_scroll, "Hotel Name (shown in reports):", "hotel_name", "Edlivky Hotel", 250)
        refresh_e = setting_row(st_scroll, "Dashboard auto-refresh (minutes, 0=off):", "auto_refresh_minutes", "5")
        timeout_e = setting_row(st_scroll, "Session timeout (minutes, 0=off):", "session_timeout_minutes", "30")

        ctk.CTkLabel(st_scroll, text="Font Size:", font=self._font(11),
                     text_color=C["text"]).pack(anchor="w", pady=(8, 4))
        font_cb = ctk.CTkComboBox(st_scroll, values=["Small", "Medium", "Large"], width=200,
                                  fg_color=C["surf"], border_color=C["border"])
        font_cb.set(self.db.get_setting("font_size", "Medium"))
        font_cb.pack(anchor="w", pady=4)

        sys_status = ctk.CTkLabel(st_scroll, text="", font=self._font(11), text_color=COLOR_SUCCESS)
        sys_status.pack(anchor="w", pady=(4, 0))

        def save_system_settings():
            if self._is_admin():
                self.db.set_setting("hotel_name", hotel_e.get().strip() or "Edlivky Hotel")
            try:
                int(refresh_e.get().strip())
                int(timeout_e.get().strip())
            except ValueError:
                sys_status.configure(text="Minutes must be integers.", text_color=COLOR_DANGER); return
            self.db.set_setting("auto_refresh_minutes", refresh_e.get().strip())
            self.db.set_setting("session_timeout_minutes", timeout_e.get().strip())
            self.db.set_setting("font_size", font_cb.get())
            self._schedule_auto_refresh()
            sys_status.configure(text="Settings saved. Reload app to apply font size.",
                                 text_color=COLOR_SUCCESS)

        ctk.CTkButton(st_scroll, text="Save Settings", fg_color=COLOR_ACCENT_GOLD,
                      text_color=COLOR_SURFACE_DARK, hover_color="#B8972F",
                      font=self._font(12, "bold"), width=200,
                      command=save_system_settings).pack(anchor="w", pady=12)

        ctk.CTkFrame(st_scroll, height=1, fg_color=C["border"]).pack(fill="x", pady=12)
        ctk.CTkLabel(st_scroll, text="KEYBOARD SHORTCUTS", font=self._font(12, "bold"),
                     text_color=C["text"]).pack(anchor="w", pady=(0, 8))
        for key, desc in [
            ("Ctrl+N",   "New Reservation"),
            ("Ctrl+R",   "Refresh current page"),
            ("Ctrl+H",   "Go to Housekeeping"),
        ]:
            krow = ctk.CTkFrame(st_scroll, fg_color="transparent")
            krow.pack(fill="x", pady=2)
            ctk.CTkLabel(krow, text=key, font=self._font(11, "bold"),
                         text_color=COLOR_ACCENT_GOLD, width=120, anchor="w").pack(side="left")
            ctk.CTkLabel(krow, text=desc, font=self._font(11),
                         text_color=C["muted"], anchor="w").pack(side="left")

        # ── Backup & Restore ──────────────────────────────────────────────────
        br = tab_frames["Backup & Restore"]
        ctk.CTkLabel(br, text="DATABASE BACKUP & RESTORE",
                     font=self._font(13, "bold"), text_color=C["text"]).pack(anchor="w", pady=(4, 6))
        ctk.CTkLabel(br,
                     text="Backup saves a copy of your entire database.\n"
                          "Restore replaces the current database with a chosen backup.",
                     font=self._font(11), text_color=C["muted"],
                     justify="left", anchor="w").pack(anchor="w", pady=(0, 16))

        ctk.CTkFrame(br, height=1, fg_color=C["border"]).pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(br, text="BACKUP", font=self._font(12, "bold"),
                     text_color=C["text"]).pack(anchor="w")
        ctk.CTkLabel(br, text="Exports the current database to a .db file.",
                     font=self._font(11), text_color=C["muted"]).pack(anchor="w", pady=(2, 8))

        br_status = ctk.CTkLabel(br, text="", font=self._font(11),
                                 text_color=COLOR_SUCCESS, wraplength=600)

        def do_backup():
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = filedialog.asksaveasfilename(
                defaultextension=".db",
                filetypes=[("SQLite Database", "*.db"), ("All files", "*.*")],
                initialfile=f"hotel_backup_{ts}.db")
            if path:
                if self.db.backup_db(path):
                    self.db.log_activity(self.current_user, "Database Backup",
                                         f"Backed up to: {path}")
                    br_status.configure(text=f"✓ Backup saved to: {path}", text_color=COLOR_SUCCESS)
                    self.toast("Database backup complete", "success")
                else:
                    br_status.configure(text="✗ Backup failed.", text_color=COLOR_DANGER)

        ctk.CTkButton(br, text="⬇ Backup Database Now", width=240, height=38,
                      fg_color=COLOR_ACCENT_GOLD, text_color=COLOR_SURFACE_DARK,
                      hover_color="#B8972F", font=self._font(12, "bold"),
                      command=do_backup).pack(anchor="w")

        ctk.CTkFrame(br, height=1, fg_color=C["border"]).pack(fill="x", pady=16)
        ctk.CTkLabel(br, text="RESTORE", font=self._font(12, "bold"),
                     text_color=C["text"]).pack(anchor="w")
        ctk.CTkLabel(br,
                     text="⚠  Restoring will overwrite ALL current data immediately.",
                     font=self._font(11), text_color=COLOR_DANGER).pack(anchor="w", pady=(2, 8))

        def do_restore():
            path = filedialog.askopenfilename(
                filetypes=[("SQLite Database", "*.db"), ("All files", "*.*")])
            if path:
                if not messagebox.askyesno("Confirm Restore",
                                           f"This will REPLACE all current data with:\n{path}\n\nContinue?"):
                    return
                if self.db.restore_db(path):
                    self.db.log_activity(self.current_user, "Database Restored",
                                         f"Restored from: {path}")
                    br_status.configure(
                        text=f"✓ Restored from: {path}. Restart recommended.", text_color=COLOR_SUCCESS)
                else:
                    br_status.configure(text="✗ Restore failed.", text_color=COLOR_DANGER)

        ctk.CTkButton(br, text="⬆ Restore from Backup", width=240, height=38,
                      fg_color="transparent", border_width=1, border_color=COLOR_DANGER,
                      text_color=COLOR_DANGER, font=self._font(12, "bold"),
                      command=do_restore).pack(anchor="w")
        br_status.pack(anchor="w", pady=(12, 0))

        # ── Documentation ─────────────────────────────────────────────────────
        dt = tab_frames["Documentation"]
        doc_scroll = ctk.CTkScrollableFrame(dt, fg_color="transparent")
        doc_scroll.pack(fill="both", expand=True)

        def doc_section(parent, number, title, lines):
            card = ctk.CTkFrame(parent, fg_color=C["card"],
                                corner_radius=6, border_width=1, border_color=C["border"])
            card.pack(fill="x", pady=(0, 8))
            hrow = ctk.CTkFrame(card, fg_color="transparent")
            hrow.pack(fill="x", padx=16, pady=(12, 6))
            ctk.CTkLabel(hrow, text=number, font=self._font(10, "bold"),
                         text_color=COLOR_ACCENT_GOLD, fg_color=C["bg"],
                         corner_radius=4, width=32, height=20).pack(side="left", padx=(0, 10))
            ctk.CTkLabel(hrow, text=title, font=self._font(12, "bold"),
                         text_color=C["text"], anchor="w").pack(side="left")
            for line in lines:
                row = ctk.CTkFrame(card, fg_color="transparent")
                row.pack(fill="x", padx=16, pady=1)
                ctk.CTkLabel(row, text="•", font=self._font(12),
                             text_color=COLOR_ACCENT_GOLD, width=18).pack(side="left", anchor="n")
                ctk.CTkLabel(row, text=line, font=self._font(11),
                             text_color=C["muted"], anchor="w",
                             wraplength=820, justify="left").pack(side="left", fill="x", pady=2)
            ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

        ctk.CTkLabel(doc_scroll, text="SYSTEM DOCUMENTATION  —  V4.7",
                     font=self._font(14, "bold"),
                     text_color=COLOR_ACCENT_GOLD, anchor="w").pack(anchor="w", pady=(0, 12))

        doc_section(doc_scroll, "01", "DASHBOARD OVERVIEW", [
            "Stat cards: Occupied, Available, Active Leases, Needs Cleaning, Gross Revenue.",
            "Revenue comparison: This Month vs Last Month side-by-side with delta indicator.",
            "Upcoming arrivals panel: next 7 days of incoming reservations.",
            "7-day occupancy bar chart. Auto-refreshes every N minutes (configurable in System settings).",
        ])
        doc_section(doc_scroll, "02", "ROOM INVENTORY", [
            "Add rooms with number, type, price, status, and optional notes.",
            "Multi-select rooms (hold Ctrl/Shift) and use right-click → Set → to bulk-change status.",
            "Right-click → View Rate History: see every price change with timestamp and who made it.",
            "Block Room button: reserve a room for a date range without a guest (maintenance windows, VIP holds).",
        ])
        doc_section(doc_scroll, "03", "GUEST REGISTRY", [
            "Guest table shows visit count (number of stays) and status (OK / BLOCKED).",
            "Notes/Preferences field stores guest preferences (e.g. 'prefers ground floor').",
            "Right-click → Blacklist / Unblacklist Guest: flags a guest with a reason. Blocked guests cannot be booked.",
            "Search matches name, phone, email, and notes fields.",
        ])
        doc_section(doc_scroll, "04", "RESERVATION MATRIX", [
            "Calendar view: hover coloured cells to see guest name and dates in the tooltip bar.",
            "Right-click → Extend Stay: moves check-out to a later date (checks for conflicts).",
            "Advance deposit checkbox on new reservation modal; shown in the reservations table.",
            "After creating a reservation, you are offered to print the check-in slip immediately.",
            "Room blocks are checked — blocked rooms cannot be booked for overlapping periods.",
        ])
        doc_section(doc_scroll, "05", "FINANCIAL LEDGER", [
            "Payment method breakdown bar always visible at the top (Cash / Card / Bank Transfer).",
            "Right-click any payment row → Print Receipt: saves a formatted .txt receipt.",
            "Monthly Report button: export a full month's payments as a .txt file.",
            "Revenue by Room Type button: opens a bar chart and table breakdown.",
        ])
        doc_section(doc_scroll, "06", "HOUSEKEEPING", [
            "Maintenance tickets now show Priority (Low/Medium/High/Critical) with colour coding.",
            "Resolve ticket modal includes a Resolution Note field — recorded for reference.",
            "Export Cleaning List: saves today's 'Needs Cleaning' rooms as a .txt for the housekeeping team.",
        ])
        doc_section(doc_scroll, "07", "NIGHT AUDIT", [
            "30-day occupancy trend line chart shown inside each audit view.",
            "Reminder banner appears if today's audit has not been saved yet (also a toast after 10pm).",
            "Save Report marks the date as saved, suppressing the reminder until midnight.",
        ])
        doc_section(doc_scroll, "08", "SYSTEM SETTINGS", [
            "Hotel Name: shown in all printed reports and the login screen.",
            "Dashboard auto-refresh: number of minutes between automatic stat reloads (0 = off).",
            "Session timeout: auto-logout after N minutes of inactivity (0 = off).",
            "Font size: Small / Medium / Large — reload app to apply.",
            "Login lockout: account locked for 5 minutes after 5 failed password attempts.",
            "Keyboard shortcuts: Ctrl+N (new booking), Ctrl+R (refresh), Ctrl+H (housekeeping).",
            "Global search bar in sidebar finds guests, rooms, and reservations instantly.",
        ])

        # ── Build Info ────────────────────────────────────────────────────────
        bi = tab_frames["Build Info"]
        bi_scroll = ctk.CTkScrollableFrame(bi, fg_color="transparent")
        bi_scroll.pack(fill="both", expand=True)

        banner = ctk.CTkFrame(bi_scroll, fg_color=C["bg"],
                              corner_radius=6, border_width=1, border_color=COLOR_ACCENT_GOLD)
        banner.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(banner, text="EDLIVKY HOTEL MANAGEMENT SYSTEM",
                     font=self._font(16, "bold"),
                     text_color=COLOR_ACCENT_GOLD).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkLabel(banner, text="Enterprise Edition  —  Build V4.7",
                     font=self._font(11), text_color=C["muted"]).pack(anchor="w", padx=20, pady=(0, 12))

        def bi_section(parent, title):
            ctk.CTkLabel(parent, text=title, font=self._font(12, "bold"),
                         text_color=COLOR_ACCENT_GOLD, anchor="w").pack(anchor="w", padx=20, pady=(12, 4))
            ctk.CTkFrame(parent, height=1, fg_color=C["border"]).pack(fill="x", padx=20)

        def bi_row(parent, label, value, vc=None):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", padx=20, pady=4)
            ctk.CTkLabel(row, text=label, font=self._font(11, "bold"),
                         text_color=C["muted"], width=200, anchor="w").pack(side="left")
            ctk.CTkLabel(row, text=value, font=self._font(11),
                         text_color=vc or C["text"], anchor="w").pack(side="left")

        for card_def in [
            ("VERSION & IDENTITY", [
                ("System Name",   "Edlivky Hotel Management System"),
                ("Version",       "V4.7  (Enterprise Edition)"),
                ("Release Date",  datetime.now().strftime("%B %Y")),
                ("Database File", "hotel_enterprise.db  (SQLite3, ACID compliant)"),
            ]),
            ("TECHNOLOGY STACK", [
                ("Language",       "Python 3.8+"),
                ("UI Framework",   "CustomTkinter  (modern themed widgets)"),
                ("Database",       "SQLite3  (embedded, zero-config)"),
                ("Charts",         "tkinter.Canvas  (no external charting library)"),
                ("Data Export",    "Python csv module  (built-in)"),
                ("External Deps",  "customtkinter  (pip install customtkinter)"),
            ]),
        ]:
            card = ctk.CTkFrame(bi_scroll, fg_color=C["card"],
                                corner_radius=6, border_width=1, border_color=C["border"])
            card.pack(fill="x", pady=(0, 10))
            bi_section(card, card_def[0])
            for label, val in card_def[1]:
                bi_row(card, label, val)
            ctk.CTkFrame(card, height=10, fg_color="transparent").pack()

        int_card = ctk.CTkFrame(bi_scroll, fg_color=C["card"],
                                corner_radius=6, border_width=1, border_color=C["border"])
        int_card.pack(fill="x", pady=(0, 10))
        bi_section(int_card, "SYSTEM INTEGRITY")
        bi_row(int_card, "ACID Transactions",  "Enabled — BEGIN/COMMIT/ROLLBACK on all writes", COLOR_SUCCESS)
        bi_row(int_card, "Foreign Keys",       "Enabled — PRAGMA foreign_keys = ON", COLOR_SUCCESS)
        bi_row(int_card, "Audit Logging",      "Active — every action recorded immutably", COLOR_SUCCESS)
        bi_row(int_card, "Schema Migration",   "Auto-migrates existing databases on startup", COLOR_SUCCESS)
        bi_row(int_card, "Password Storage",   "Plain text ⚠ — upgrade to hashing in production", COLOR_DANGER)
        ctk.CTkFrame(int_card, height=10, fg_color="transparent").pack()

        show_tab("Security")


if __name__ == "__main__":
    app = HotelSystem()
    app.mainloop()
