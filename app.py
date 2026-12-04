import os
import json
import calendar as pycalendar
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
                  DATABASE=os.path.join(app.instance_path, "goals.db"), SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1")
os.makedirs(app.instance_path, exist_ok=True)


def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def init_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS goals(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, title TEXT NOT NULL, description TEXT DEFAULT '', category TEXT DEFAULT 'Personal', priority TEXT DEFAULT 'Medium', target_date TEXT, specific TEXT DEFAULT '', measurable TEXT DEFAULT '', achievable TEXT DEFAULT '', relevant TEXT DEFAULT '', completed INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, goal_id INTEGER REFERENCES goals ON DELETE SET NULL, title TEXT NOT NULL, due_date TEXT, completed INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS habits(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, title TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id,title));
    CREATE TABLE IF NOT EXISTS habit_logs(id INTEGER PRIMARY KEY, habit_id INTEGER NOT NULL REFERENCES habits ON DELETE CASCADE, log_date TEXT NOT NULL, UNIQUE(habit_id,log_date));
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, body TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS awards(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, code TEXT NOT NULL, awarded_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id,code));
    CREATE TABLE IF NOT EXISTS xp_events(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, event_type TEXT NOT NULL, event_id TEXT NOT NULL, points INTEGER NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id,event_type,event_id));
    CREATE TABLE IF NOT EXISTS milestones(id INTEGER PRIMARY KEY, goal_id INTEGER NOT NULL REFERENCES goals ON DELETE CASCADE, title TEXT NOT NULL, due_date TEXT, completed INTEGER NOT NULL DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS daily_logs(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, log_date TEXT NOT NULL, accomplishments TEXT DEFAULT '', focus_minutes INTEGER DEFAULT 0, mood TEXT DEFAULT '', energy INTEGER DEFAULT 3, UNIQUE(user_id,log_date));
    CREATE TABLE IF NOT EXISTS challenges(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, code TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT NOT NULL, target INTEGER NOT NULL, UNIQUE(user_id,code,start_date));
    ''')
    migrations = {
        "goals": {"start_date": "TEXT", "progress": "INTEGER NOT NULL DEFAULT 0", "completed_at": "TEXT"},
        "tasks": {"description": "TEXT DEFAULT ''", "priority": "TEXT DEFAULT 'Medium'", "status": "TEXT NOT NULL DEFAULT 'To Do'", "completed_at": "TEXT"},
        "habits": {"frequency": "TEXT NOT NULL DEFAULT 'Daily'"},
        "notes": {"mood": "TEXT DEFAULT ''", "energy": "INTEGER DEFAULT 3", "focus_minutes": "INTEGER DEFAULT 0"},
    }
    for table, columns in migrations.items():
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                if table == "tasks" and name == "status":
                    conn.execute("UPDATE tasks SET status=CASE WHEN completed=1 THEN 'Completed' ELSE 'To Do' END")
                if name == "completed_at":
                    conn.execute(f"UPDATE {table} SET completed_at=created_at WHERE completed=1")
    conn.commit()
    conn.close()


init_db()


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        if not token or not secrets.compare_digest(token, request.form.get("csrf_token", "")):
            abort(400, "Invalid form token. Refresh the page and try again.")


@app.context_processor
def globals_for_templates():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    user=db().execute("SELECT * FROM users WHERE id=?",(session["user_id"],)).fetchone() if session.get("user_id") else None
    return {"csrf_token": session["csrf_token"], "today": date.today().isoformat(), "user":user}


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped


def own(table, item_id):
    row = db().execute(f"SELECT * FROM {table} WHERE id=? AND user_id=?", (item_id, session["user_id"])).fetchone()
    if not row:
        abort(404)
    return row


def award_xp(event_type, event_id, points):
    db().execute("INSERT OR IGNORE INTO xp_events(user_id,event_type,event_id,points) VALUES(?,?,?,?)",
                 (session["user_id"], str(event_type), str(event_id), points))


def valid_date(value):
    if not value:
        return True
    try:
        date.fromisoformat(value)
        return len(value) == 10
    except ValueError:
        return False


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name=request.form.get("name", "").strip(); email=request.form.get("email", "").strip().lower(); password=request.form.get("password", "")
        if not name or len(name)>80 or "@" not in email or len(password)<8:
            flash("Enter a name, valid email, and password of at least 8 characters.", "error")
        else:
            try:
                cur=db().execute("INSERT INTO users(name,email,password) VALUES(?,?,?)",(name,email,generate_password_hash(password))); db().commit()
                session.clear(); session["user_id"]=cur.lastrowid; return redirect(url_for("home"))
            except sqlite3.IntegrityError: flash("That email is already registered.","error")
    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user=db().execute("SELECT * FROM users WHERE email=?",(request.form.get("email", "").strip().lower(),)).fetchone()
        if user and check_password_hash(user["password"],request.form.get("password", "")):
            session.clear(); session["user_id"]=user["id"]; return redirect(url_for("home"))
        flash("Email or password is incorrect.","error")
    return render_template("auth.html", mode="login")


@app.post("/logout")
@login_required
def logout():
    session.clear(); return redirect(url_for("login"))


@app.route("/", methods=["GET", "POST"])
@login_required
def home():
    conn, uid=db(),session["user_id"]
    if request.method=="POST":
        title=request.form.get("title", "").strip()
        category=request.form.get("category","Personal"); priority=request.form.get("priority","Medium")
        target=request.form.get("target_date",""); start=request.form.get("start_date","")
        smart={key:request.form.get(key," ").strip() for key in ("specific","measurable","achievable","relevant")}
        if not title or len(title)>160: flash("Goal title is required (up to 160 characters).","error")
        elif category not in {"Personal","Career","Health","Learning","Finance","Other"} or priority not in {"Low","Medium","High"}: flash("Choose a valid category and priority.","error")
        elif any(not value for value in smart.values()): flash("Complete all four SMART detail fields.","error")
        elif not target or not valid_date(target) or not valid_date(start): flash("SMART goals need a valid target date.","error")
        elif start and start>target: flash("Start date must be before the target date.","error")
        else:
            cur=conn.execute("INSERT INTO goals(user_id,title,description,category,priority,target_date,start_date,specific,measurable,achievable,relevant) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
             (uid,title,request.form.get("description", "").strip()[:1000],category,priority,target or None,start or None,
              smart["specific"][:300],smart["measurable"][:300],smart["achievable"][:300],smart["relevant"][:300]))
            conn.commit(); flash("Goal created.","success"); return redirect(url_for("home"))
    q=request.args.get("q", "").strip(); status=request.args.get("status","all"); category=request.args.get("category","all")
    ordering={"due":"target_date IS NULL,target_date","priority":"CASE priority WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END","title":"title COLLATE NOCASE","created":"created_at DESC"}.get(request.args.get("sort"),"created_at DESC")
    where=["user_id=?"]; args=[uid]
    if q: where.append("(title LIKE ? OR description LIKE ?)"); args.extend([f"%{q}%",f"%{q}%"])
    if status in ("active","completed"): where.append("completed=?"); args.append(status=="completed")
    if category!="all": where.append("category=?"); args.append(category)
    goals=conn.execute(f"SELECT * FROM goals WHERE {' AND '.join(where)} ORDER BY {ordering}",args).fetchall()
    goal_milestones={goal["id"]:conn.execute("SELECT * FROM milestones WHERE goal_id=? ORDER BY due_date IS NULL,due_date,id",(goal["id"],)).fetchall() for goal in goals}
    all_goals=conn.execute("SELECT * FROM goals WHERE user_id=?",(uid,)).fetchall()
    task_q=request.args.get("task_q", "").strip(); task_status=request.args.get("task_status","all")
    task_sort={"due":"t.due_date IS NULL,t.due_date","priority":"CASE t.priority WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END","title":"t.title COLLATE NOCASE","status":"CASE t.status WHEN 'To Do' THEN 0 WHEN 'In Progress' THEN 1 ELSE 2 END"}.get(request.args.get("task_sort"),"CASE t.status WHEN 'To Do' THEN 0 WHEN 'In Progress' THEN 1 ELSE 2 END,t.due_date IS NULL,t.due_date")
    task_where=["t.user_id=?"]; task_args=[uid]
    if task_q: task_where.append("(t.title LIKE ? OR t.description LIKE ?)"); task_args.extend([f"%{task_q}%",f"%{task_q}%"])
    if task_status in {"To Do","In Progress","Completed"}: task_where.append("t.status=?"); task_args.append(task_status)
    tasks=conn.execute(f"SELECT t.*,g.title goal_title FROM tasks t LEFT JOIN goals g ON g.id=t.goal_id WHERE {' AND '.join(task_where)} ORDER BY {task_sort} LIMIT 30",task_args).fetchall()
    week_start=(date.today()-timedelta(days=date.today().weekday())).isoformat()
    habits=conn.execute("SELECT h.*,CASE WHEN h.frequency='Weekly' THEN EXISTS(SELECT 1 FROM habit_logs l WHERE l.habit_id=h.id AND l.log_date BETWEEN ? AND ?) ELSE EXISTS(SELECT 1 FROM habit_logs l WHERE l.habit_id=h.id AND l.log_date=?) END done_today FROM habits h WHERE user_id=? ORDER BY id DESC",(week_start,date.today().isoformat(),date.today().isoformat(),uid)).fetchall()
    habit_rows=[]
    for habit in habits:
        logs=conn.execute("SELECT log_date FROM habit_logs WHERE habit_id=? ORDER BY log_date DESC",(habit["id"],)).fetchall()
        if habit["frequency"]=="Weekly":
            weeks=sorted({date.fromisoformat(r["log_date"])-timedelta(days=date.fromisoformat(r["log_date"]).weekday()) for r in logs})
            expected=date.today()-timedelta(days=date.today().weekday())
            if expected not in weeks: expected-=timedelta(days=7)
            streak=0
            while expected in weeks: streak+=1; expected-=timedelta(days=7)
            run=longest=0; previous=None
            for logged in weeks:
                run=run+1 if previous and logged==previous+timedelta(days=7) else 1; longest=max(longest,run); previous=logged
        else:
            streak=0; expected=date.today() if habit["done_today"] else date.today()-timedelta(days=1)
            for log in logs:
                logged=date.fromisoformat(log["log_date"])
                if logged==expected: streak+=1; expected-=timedelta(days=1)
                else: break
            ascending=[date.fromisoformat(r["log_date"]) for r in reversed(logs)]
            run=longest=0; previous=None
            for logged in ascending:
                run=run+1 if previous and logged==previous+timedelta(days=1) else 1; longest=max(longest,run); previous=logged
        if streak>=7:
            conn.execute("INSERT OR IGNORE INTO awards(user_id,code) VALUES(?,?)",(uid,f"habit_7_{habit['id']}"))
            award_xp("habit-streak",habit["id"],25)
        habit_rows.append({**dict(habit),"streak":streak,"longest_streak":longest})
    counts=conn.execute("SELECT SUM(completed=1) done,SUM(completed=0) open FROM tasks WHERE user_id=?",(uid,)).fetchone()
    due=conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND completed=0 AND due_date BETWEEN ? AND ?",(uid,date.today().isoformat(),(date.today()+timedelta(days=3)).isoformat())).fetchone()[0]
    xp=conn.execute("SELECT COALESCE(SUM(points),0) FROM xp_events WHERE user_id=?",(uid,)).fetchone()[0]
    log_dates=[r[0] for r in conn.execute("SELECT DISTINCT l.log_date FROM habit_logs l JOIN habits h ON h.id=l.habit_id WHERE h.user_id=? ORDER BY l.log_date DESC",(uid,)).fetchall()]
    streak=0; expected=date.today()
    for logged in log_dates:
        logged_date=date.fromisoformat(logged)
        if logged_date==expected: streak+=1; expected-=timedelta(days=1)
        elif streak==0 and logged_date==date.today()-timedelta(days=1): streak=1; expected-=timedelta(days=1)
        else: break
    habit_total=conn.execute("SELECT COUNT(*) FROM habits WHERE user_id=?",(uid,)).fetchone()[0]
    week_start=(date.today()-timedelta(days=date.today().weekday())).isoformat()
    habit_done=conn.execute("SELECT COUNT(*) FROM habits h WHERE h.user_id=? AND ((h.frequency='Daily' AND EXISTS(SELECT 1 FROM habit_logs l WHERE l.habit_id=h.id AND l.log_date=?)) OR (h.frequency='Weekly' AND EXISTS(SELECT 1 FROM habit_logs l WHERE l.habit_id=h.id AND l.log_date BETWEEN ? AND ?)))",(uid,date.today().isoformat(),week_start,date.today().isoformat())).fetchone()[0]
    task_counts={r["status"]:r["n"] for r in conn.execute("SELECT status,COUNT(*) n FROM tasks WHERE user_id=? GROUP BY status",(uid,)).fetchall()}
    week_labels=[]; week_values=[]
    for offset in range(6,-1,-1):
        day=date.today()-timedelta(days=offset); week_labels.append(day.strftime("%a"))
        week_values.append(conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='Completed' AND date(completed_at)=?",(uid,day.isoformat())).fetchone()[0])
    today_log=conn.execute("SELECT * FROM daily_logs WHERE user_id=? AND log_date=?",(uid,date.today().isoformat())).fetchone()
    daily_messages=("Make room for one important thing today.","Progress is built in the small things you repeat.","You do not need perfect conditions to begin.","A clear next step is enough for today.","Keep showing up; the results will follow.","Your pace is valid. Keep moving forward.","Small wins still move you toward the big one.")
    daily_message=daily_messages[date.today().toordinal()%len(daily_messages)]
    monday=date.today()-timedelta(days=date.today().weekday())
    challenge_week_start=monday.isoformat(); challenge_today=date.today().isoformat()
    conn.execute("INSERT OR IGNORE INTO challenges(user_id,code,start_date,end_date,target) VALUES(?, 'daily_task',?,?,1)",(uid,challenge_today,challenge_today))
    conn.execute("INSERT OR IGNORE INTO challenges(user_id,code,start_date,end_date,target) VALUES(?, 'weekly_tasks',?,?,5)",(uid,challenge_week_start,(monday+timedelta(days=6)).isoformat()))
    daily_progress=conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='Completed' AND date(completed_at)=?",(uid,challenge_today)).fetchone()[0]
    weekly_progress=conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='Completed' AND date(completed_at) BETWEEN ? AND ?",(uid,challenge_week_start,(monday+timedelta(days=6)).isoformat())).fetchone()[0]
    if daily_progress: award_xp("challenge",f"daily:{challenge_today}",5)
    if weekly_progress>=5: award_xp("challenge",f"weekly:{challenge_week_start}",25)
    conn.commit()
    xp=conn.execute("SELECT COALESCE(SUM(points),0) FROM xp_events WHERE user_id=?",(uid,)).fetchone()[0]
    return render_template("index.html",goals=goals,all_goals=all_goals,tasks=tasks,habits=habit_rows,user=conn.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone(),
      total=len(all_goals),completed=sum(x["completed"] for x in all_goals),task_done=counts["done"] or 0,task_open=counts["open"] or 0,due_soon=due,
      awards=conn.execute("SELECT code FROM awards WHERE user_id=?",(uid,)).fetchall(),q=q,status=status,category=category,sort=request.args.get("sort","created"),
      xp=xp,level=xp//100+1,streak=streak,habit_rate=round(habit_done/habit_total*100) if habit_total else 0,
      pending_tasks=task_counts.get("To Do",0)+task_counts.get("In Progress",0),week_labels=week_labels,week_values=week_values,today_log=today_log,goal_milestones=goal_milestones,
      challenges=[{"label":"Complete a task today","progress":min(daily_progress,1),"target":1},{"label":"Complete 5 tasks this week","progress":min(weekly_progress,5),"target":5}],task_q=task_q,task_status=task_status,task_sort=request.args.get("task_sort","status"),daily_message=daily_message)


@app.post("/goal/<int:item_id>/edit")
@login_required
def edit_goal(item_id):
    goal=own("goals",item_id); title=request.form.get("title", "").strip()
    target=request.form.get("target_date",goal["target_date"] or "")
    if not title or len(title)>160: flash("Enter a goal title up to 160 characters.","error")
    elif request.form.get("category",goal["category"]) not in {"Personal","Career","Health","Learning","Finance","Other"} or request.form.get("priority",goal["priority"]) not in {"Low","Medium","High"}: flash("Choose a valid category and priority.","error")
    elif not target or not valid_date(target): flash("SMART goals need a valid target date.","error")
    else:
        progress=request.form.get("progress",str(goal["progress"])); start=request.form.get("start_date",goal["start_date"] or "")
        smart={key:request.form.get(key,goal[key] or "").strip() for key in ("specific","measurable","achievable","relevant")}
        if any(not value for value in smart.values()):
            flash("Complete all four SMART detail fields.","error")
            return redirect(url_for("home"))
        if not progress.isdigit() or not 0<=int(progress)<=100 or not valid_date(start) or (start and start>target):
            flash("Progress must be 0-100 and dates must be valid.","error")
            return redirect(url_for("home"))
        db().execute("UPDATE goals SET title=?,description=?,category=?,priority=?,target_date=?,start_date=?,progress=?,specific=?,measurable=?,achievable=?,relevant=? WHERE id=? AND user_id=?",
         (title,request.form.get("description",goal["description"])[:1000],request.form.get("category",goal["category"]),request.form.get("priority",goal["priority"]),target or None,start or None,int(progress),smart["specific"][:300],smart["measurable"][:300],smart["achievable"][:300],smart["relevant"][:300],item_id,session["user_id"]))
        db().commit(); flash("Goal updated.","success")
    return redirect(url_for("home"))


@app.post("/goal/<int:item_id>/toggle")
@login_required
def toggle_goal(item_id):
    goal=own("goals",item_id); done=not goal["completed"]; conn=db()
    conn.execute("UPDATE goals SET completed=?,progress=CASE WHEN ? THEN 100 ELSE progress END,completed_at=? WHERE id=?",(done,done,datetime.now().isoformat(timespec="seconds") if done else None,item_id))
    if done:
        conn.execute("INSERT OR IGNORE INTO awards(user_id,code) VALUES(?, 'first_goal')",(session["user_id"],))
        award_xp("goal", goal["id"], 50)
    conn.commit(); return redirect(request.referrer or url_for("home"))


@app.post("/goal/<int:item_id>/delete")
@login_required
def delete_goal(item_id):
    own("goals",item_id); db().execute("DELETE FROM goals WHERE id=?",(item_id,)); db().commit(); return redirect(url_for("home"))


@app.post("/task")
@login_required
def add_task():
    title=request.form.get("title", "").strip(); goal_id=request.form.get("goal_id") or None; conn=db()
    if not title or len(title)>160: flash("Task title is required (up to 160 characters).","error")
    elif goal_id and not conn.execute("SELECT 1 FROM goals WHERE id=? AND user_id=?",(goal_id,session["user_id"])).fetchone(): abort(404)
    elif request.form.get("priority","Medium") not in {"Low","Medium","High"} or request.form.get("status","To Do") not in {"To Do","In Progress"}: flash("Choose valid task priority and status.","error")
    elif not valid_date(request.form.get("due_date", "")): flash("Enter a valid task deadline.","error")
    else: conn.execute("INSERT INTO tasks(user_id,goal_id,title,due_date,description,priority,status) VALUES(?,?,?,?,?,?,?)",(session["user_id"],goal_id,title,request.form.get("due_date") or None,request.form.get("description","").strip()[:1000],request.form.get("priority","Medium"),request.form.get("status","To Do"))); conn.commit()
    return redirect(url_for("home"))


@app.post("/task/<int:item_id>/status")
@login_required
def update_task_status(item_id):
    task=own("tasks",item_id); status=request.form.get("status")
    if status not in {"To Do","In Progress","Completed"}:
        abort(400)
    done=status=="Completed"; conn=db()
    conn.execute("UPDATE tasks SET status=?,completed=?,completed_at=? WHERE id=?",(status,done,datetime.now().isoformat(timespec="seconds") if done else None,item_id))
    if done and not task["completed"]:
        conn.execute("INSERT OR IGNORE INTO awards(user_id,code) VALUES(?, 'first_task')",(session["user_id"],))
        award_xp("task",task["id"],10)
    conn.commit(); return redirect(request.referrer or url_for("home"))


@app.post("/task/<int:item_id>/edit")
@login_required
def edit_task(item_id):
    task=own("tasks",item_id); title=request.form.get("title","").strip(); due=request.form.get("due_date",task["due_date"] or "")
    if not title or len(title)>160 or not valid_date(due) or request.form.get("priority",task["priority"]) not in {"Low","Medium","High"}:
        flash("Enter a task title and valid deadline.","error")
    else:
        db().execute("UPDATE tasks SET title=?,description=?,due_date=?,priority=? WHERE id=?",(title,request.form.get("description",task["description"])[:1000],due or None,request.form.get("priority",task["priority"]),item_id)); db().commit()
    return redirect(url_for("home"))


@app.post("/task/<int:item_id>/toggle")
@login_required
def toggle_task(item_id):
    task=own("tasks",item_id); done=not task["completed"]; conn=db(); conn.execute("UPDATE tasks SET completed=?,status=?,completed_at=? WHERE id=?",(done,"Completed" if done else "To Do",datetime.now().isoformat(timespec="seconds") if done else None,item_id))
    if done:
        conn.execute("INSERT OR IGNORE INTO awards(user_id,code) VALUES(?, 'first_task')",(session["user_id"],))
        award_xp("task", task["id"], 10)
    conn.commit(); return redirect(request.referrer or url_for("home"))


@app.post("/task/<int:item_id>/delete")
@login_required
def delete_task(item_id):
    own("tasks",item_id); db().execute("DELETE FROM tasks WHERE id=?",(item_id,)); db().commit(); return redirect(url_for("home"))


@app.post("/habit")
@login_required
def add_habit():
    title=request.form.get("title", "").strip(); conn=db()
    frequency=request.form.get("frequency","Daily")
    if not title or len(title)>100 or frequency not in {"Daily","Weekly"}: flash("Enter a habit and valid frequency.","error")
    else:
        try: conn.execute("INSERT INTO habits(user_id,title,frequency) VALUES(?,?,?)",(session["user_id"],title,frequency)); conn.commit()
        except sqlite3.IntegrityError: flash("That habit already exists.","info")
    return redirect(url_for("home"))


@app.post("/habit/<int:item_id>/check")
@login_required
def check_habit(item_id):
    habit=own("habits",item_id); conn=db(); cur=conn.execute("INSERT OR IGNORE INTO habit_logs(habit_id,log_date) VALUES(?,?)",(habit["id"],date.today().isoformat()))
    if cur.rowcount: award_xp("habit",f"{habit['id']}:{date.today().isoformat()}",5)
    conn.commit(); return redirect(url_for("home"))


@app.route("/habit/<int:item_id>/history")
@login_required
def habit_history(item_id):
    habit=own("habits",item_id); conn=db(); first=date.today()-timedelta(days=29)
    logged={r[0] for r in conn.execute("SELECT log_date FROM habit_logs WHERE habit_id=? AND log_date>=?",(item_id,first.isoformat())).fetchall()}
    days=[{"date":first+timedelta(days=i),"done":(first+timedelta(days=i)).isoformat() in logged} for i in range(30)]
    this_week=sum((date.today()-timedelta(days=date.today().weekday())<=d["date"]<=date.today()) and d["done"] for d in days)
    this_month=conn.execute("SELECT COUNT(*) FROM habit_logs WHERE habit_id=? AND log_date>=date('now','start of month')",(item_id,)).fetchone()[0]
    return render_template("habit_history.html",habit=habit,days=days,week_count=this_week,month_count=this_month)


@app.post("/daily-log")
@login_required
def save_daily_log():
    focus=request.form.get("focus_minutes","0"); energy=request.form.get("energy","3"); mood=request.form.get("mood","")
    if not focus.isdigit() or not 0<=int(focus)<=1440 or not energy.isdigit() or not 1<=int(energy)<=5 or mood not in {"","Great","Good","Okay","Low","Stressed"}:
        flash("Check the focus, mood and energy values.","error")
    else:
        conn=db(); day=date.today().isoformat()
        conn.execute("INSERT INTO daily_logs(user_id,log_date,accomplishments,focus_minutes,mood,energy) VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,log_date) DO UPDATE SET accomplishments=excluded.accomplishments,focus_minutes=excluded.focus_minutes,mood=excluded.mood,energy=excluded.energy",
          (session["user_id"],day,request.form.get("accomplishments","").strip()[:2000],int(focus),mood,int(energy)))
        award_xp("daily-log",day,2); conn.commit(); flash("Today's log saved.","success")
    return redirect(url_for("home")+"#daily-log")


@app.post("/goal/<int:goal_id>/milestone")
@login_required
def add_milestone(goal_id):
    own("goals",goal_id); title=request.form.get("title","").strip(); due=request.form.get("due_date","")
    if not title or len(title)>160 or not valid_date(due): flash("Enter a milestone and valid date.","error")
    else: db().execute("INSERT INTO milestones(goal_id,title,due_date) VALUES(?,?,?)",(goal_id,title,due or None)); db().commit()
    return redirect(url_for("home"))


@app.post("/milestone/<int:item_id>/toggle")
@login_required
def toggle_milestone(item_id):
    milestone=db().execute("SELECT m.*,g.user_id FROM milestones m JOIN goals g ON g.id=m.goal_id WHERE m.id=? AND g.user_id=?",(item_id,session["user_id"])).fetchone()
    if not milestone: abort(404)
    done=not milestone["completed"]; conn=db(); conn.execute("UPDATE milestones SET completed=? WHERE id=?",(done,item_id))
    total=conn.execute("SELECT COUNT(*) FROM milestones WHERE goal_id=?",(milestone["goal_id"],)).fetchone()[0]
    complete=conn.execute("SELECT COUNT(*) FROM milestones WHERE goal_id=? AND completed=1",(milestone["goal_id"],)).fetchone()[0]
    if total: conn.execute("UPDATE goals SET progress=? WHERE id=?",(round(complete*100/total),milestone["goal_id"]))
    if done: award_xp("milestone",item_id,5)
    conn.commit(); return redirect(url_for("home"))


@app.post("/milestone/<int:item_id>/delete")
@login_required
def delete_milestone(item_id):
    item=db().execute("SELECT m.id,m.goal_id FROM milestones m JOIN goals g ON g.id=m.goal_id WHERE m.id=? AND g.user_id=?",(item_id,session["user_id"])).fetchone()
    if not item: abort(404)
    conn=db(); conn.execute("DELETE FROM milestones WHERE id=?",(item_id,))
    total=conn.execute("SELECT COUNT(*) FROM milestones WHERE goal_id=?",(item["goal_id"],)).fetchone()[0]
    done=conn.execute("SELECT COUNT(*) FROM milestones WHERE goal_id=? AND completed=1",(item["goal_id"],)).fetchone()[0]
    if total: conn.execute("UPDATE goals SET progress=? WHERE id=?",(round(done*100/total),item["goal_id"]))
    conn.commit(); return redirect(url_for("home"))


@app.post("/note")
@login_required
def add_note():
    body=request.form.get("body", "").strip()
    if body and len(body)<=3000: db().execute("INSERT INTO notes(user_id,body) VALUES(?,?)",(session["user_id"],body)); db().commit()
    else: flash("Write a note up to 3,000 characters.","error")
    return redirect(url_for("profile")+"#journal")


@app.route("/reports")
@login_required
def reports():
    conn,uid=db(),session["user_id"]; week=(date.today()-timedelta(days=6)).isoformat()
    habits=conn.execute("SELECT COUNT(*) FROM habits WHERE user_id=?",(uid,)).fetchone()[0]
    expected=conn.execute("SELECT COALESCE(SUM(CASE frequency WHEN 'Weekly' THEN 1 ELSE 7 END),0) FROM habits WHERE user_id=?",(uid,)).fetchone()[0]
    log_days=conn.execute("SELECT COALESCE(SUM(CASE WHEN h.frequency='Weekly' THEN CASE WHEN EXISTS(SELECT 1 FROM habit_logs x WHERE x.habit_id=h.id AND x.log_date>=date('now','-6 days')) THEN 1 ELSE 0 END ELSE (SELECT COUNT(*) FROM habit_logs x WHERE x.habit_id=h.id AND x.log_date>=date('now','-6 days')) END),0) FROM habits h WHERE h.user_id=?",(uid,)).fetchone()[0]
    goal_count=conn.execute("SELECT COUNT(*) FROM goals WHERE user_id=?",(uid,)).fetchone()[0]
    return render_template("reports.html",completed_goals=conn.execute("SELECT COUNT(*) FROM goals WHERE user_id=? AND completed=1",(uid,)).fetchone()[0],completed_tasks=conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND completed=1",(uid,)).fetchone()[0],week_tasks=conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND completed=1 AND date(completed_at)>=?",(uid,week)).fetchone()[0],month_tasks=conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND completed=1 AND date(completed_at)>=date('now','start of month')",(uid,)).fetchone()[0],categories=conn.execute("SELECT category,COUNT(*) count FROM goals WHERE user_id=? GROUP BY category",(uid,)).fetchall(),habit_rate=round(log_days/expected*100) if expected else 0,goal_count=goal_count)


@app.route("/api/weekly")
@login_required
def weekly_data():
    labels=[]; values=[]; conn=db(); uid=session["user_id"]
    for offset in range(6,-1,-1):
        day=date.today()-timedelta(days=offset); labels.append(day.strftime("%a"))
        values.append(conn.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND completed=1 AND date(completed_at)=?",(uid,day.isoformat())).fetchone()[0])
    return {"labels":labels,"values":values}


@app.route("/api/monthly")
@login_required
def monthly_data():
    labels=[]; values=[]; conn=db(); uid=session["user_id"]
    current=date.today().replace(day=1)
    months=[]
    for offset in range(5,-1,-1):
        year=current.year; month=current.month-offset
        while month<=0: year-=1; month+=12
        months.append(date(year,month,1))
    for month in months:
        next_month=date(month.year+1,1,1) if month.month==12 else date(month.year,month.month+1,1)
        labels.append(month.strftime("%b %Y"))
        values.append(conn.execute("SELECT COUNT(*) FROM goals WHERE user_id=? AND completed=1 AND date(completed_at)>=? AND date(completed_at)<?",(uid,month.isoformat(),next_month.isoformat())).fetchone()[0])
    return {"labels":labels,"values":values}


@app.route("/calendar")
@login_required
def calendar():
    conn=db(); uid=session["user_id"]; view=request.args.get("view","month")
    if view not in {"month","week","day"}: view="month"
    selected=request.args.get("date",date.today().isoformat())
    if not valid_date(selected): selected=date.today().isoformat()
    chosen=date.fromisoformat(selected)
    if view=="day": days=[chosen]
    elif view=="week":
        monday=chosen-timedelta(days=chosen.weekday()); days=[monday+timedelta(days=n) for n in range(7)]
    else:
        month_start=chosen.replace(day=1); weeks=pycalendar.Calendar(firstweekday=0).monthdatescalendar(chosen.year,chosen.month)
        days=[d for week in weeks for d in week]
    events=conn.execute("SELECT title,target_date event_date,'Goal' kind,completed FROM goals WHERE user_id=? AND target_date IS NOT NULL UNION ALL SELECT title,due_date,'Task',completed FROM tasks WHERE user_id=? AND due_date IS NOT NULL UNION ALL SELECT m.title,m.due_date,'Milestone',m.completed FROM milestones m JOIN goals g ON g.id=m.goal_id WHERE g.user_id=? AND m.due_date IS NOT NULL ORDER BY event_date",(uid,uid,uid)).fetchall()
    event_map={d.isoformat():[] for d in days}
    for event in events:
        if event["event_date"] in event_map: event_map[event["event_date"]].append(event)
    return render_template("calendar.html",days=days,event_map=event_map,view=view,selected=selected,month_title=chosen.strftime("%B %Y"),today=date.today().isoformat())


@app.route("/assistant",methods=["GET","POST"])
@login_required
def assistant():
    goal=request.form.get("goal", "").strip(); plan=session.get("pending_plan")
    if request.method=="POST" and request.form.get("action")=="approve":
        if not plan: flash("Generate a plan before approving it.","error")
        elif request.form.get("category","Personal") not in {"Personal","Career","Health","Learning","Finance","Other"} or request.form.get("priority","Medium") not in {"Low","Medium","High"} or not request.form.get("target_date") or not valid_date(request.form.get("target_date","")): flash("Choose a valid category, priority and target date.","error")
        else:
            conn=db(); cur=conn.execute("INSERT INTO goals(user_id,title,description,category,priority,target_date,specific,measurable,achievable,relevant) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (session["user_id"],plan["title"],plan["description"],request.form.get("category","Personal"),request.form.get("priority","Medium"),request.form.get("target_date") or None,plan["title"],"Complete the listed milestones and tasks","Split into practical weekly actions","User-approved plan"))
            for title in plan["milestones"]: conn.execute("INSERT INTO milestones(goal_id,title) VALUES(?,?)",(cur.lastrowid,title))
            for title in plan["tasks"]: conn.execute("INSERT INTO tasks(user_id,goal_id,title,priority) VALUES(?,?,?,'Medium')",(session["user_id"],cur.lastrowid,title))
            conn.commit(); session.pop("pending_plan",None); flash("Approved plan saved with its milestones and tasks.","success"); return redirect(url_for("home"))
    elif request.method=="POST":
        if not goal or len(goal)>300: flash("Describe your goal in 1-300 characters.","error"); plan=None
        else:
            plan={"title":goal[:160],"description":goal,"milestones":["Define a measurable finish line","Complete the first half of the work","Review progress and finish the goal"],"tasks":["Write down the next small action","Schedule two focused work sessions","Review progress at the end of the week"]}
            if os.environ.get("OPENAI_API_KEY"):
                try:
                    from openai import OpenAI
                    response=OpenAI().responses.create(model=os.environ.get("OPENAI_MODEL","gpt-4o-mini"),input=[{"role":"system","content":"Create a realistic personal goal plan. Return only JSON with keys title (string), description (string), milestones (array of 3 short strings), tasks (array of 4-6 short strings). Keep titles actionable, safe, specific, and concise."},{"role":"user","content":goal}])
                    result=json.loads(response.output_text)
                    plan={"title":str(result.get("title",goal))[:160],"description":str(result.get("description",goal))[:1000],"milestones":[str(x)[:160] for x in result.get("milestones",[])[:8]],"tasks":[str(x)[:160] for x in result.get("tasks",[])[:12]]}
                    if not plan["milestones"] or not plan["tasks"]: raise ValueError("Incomplete AI plan")
                except Exception: flash("AI generation was unavailable. A local starter plan is shown instead.","info")
            else: flash("Set OPENAI_API_KEY to enable AI generation. This starter plan was generated locally.","info")
            session["pending_plan"]=plan
    return render_template("assistant.html",goal=goal,plan=plan)


@app.route("/profile",methods=["GET","POST"])
@login_required
def profile():
    if request.method=="POST":
        name=request.form.get("name", "").strip()
        if not name or len(name)>80: flash("Name is required (up to 80 characters).","error")
        else: db().execute("UPDATE users SET name=? WHERE id=?",(name,session["user_id"])); db().commit(); flash("Profile saved.","success")
    conn=db(); uid=session["user_id"]
    return render_template("profile.html",user=conn.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone(),notes=conn.execute("SELECT * FROM notes WHERE user_id=? ORDER BY created_at DESC LIMIT 30",(uid,)).fetchall(),daily_logs=conn.execute("SELECT * FROM daily_logs WHERE user_id=? ORDER BY log_date DESC LIMIT 30",(uid,)).fetchall(),awards=conn.execute("SELECT * FROM awards WHERE user_id=? ORDER BY awarded_at DESC",(uid,)).fetchall(),xp=conn.execute("SELECT COALESCE(SUM(points),0) FROM xp_events WHERE user_id=?",(uid,)).fetchone()[0])


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
