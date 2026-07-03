from flask import Flask, render_template, jsonify, request
from flask_socketio import SocketIO, emit
import json, os
from datetime import datetime

app = Flask(__name__)
app.config['SECRET_KEY'] = 'penalty2026'
socketio = SocketIO(app, cors_allowed_origins="*")

DATA_FILE = os.path.join(os.path.dirname(__file__), 'data.json')

# ── Master team pool ───────────────────────────────────────────────
TEAM_POOL = [
    {"id": 0, "name_zh": "深圳子空间机器人有限公司",    "name_en": "Shenzhen Subspace Robotics",                    "robot": "Neme H0"},
    {"id": 1, "name_zh": "天树探界（北京）科技有限公司", "name_en": "Tianshutanjie (Beijing)",                       "robot": "Booster K1"},
    {"id": 2, "name_zh": "中移（杭州）信息技术有限公司", "name_en": "China Mobile (Hangzhou) Information Technology", "robot": "CM-H2-A"},
    {"id": 3, "name_zh": "杭州千寻机器人有限公司",       "name_en": "Hangzhou Qianxun Robotics",                     "robot": "Unitree R1"},
    {"id": 4, "name_zh": "杭州中领未来科技有限公司",     "name_en": "Hangzhou Zhongling Future Technology",          "robot": "Unitree G1-edu2"},
    {"id": 5, "name_zh": "海南中启具身科技有限公司",     "name_en": "Hainan Zhongqi Embodied Technology",            "robot": "Agibot Lingxi X2"},
    {"id": 6, "name_zh": "北京云泽智汇科技有限公司",     "name_en": "Beijing Yunze Zhihui Science & Technology",     "robot": "Booster K1"},
    {"id": 7, "name_zh": "杭州星枢智能机器人有限公司",   "name_en": "Hangzhou Star Pivot Intelligent Robotics",      "robot": "Noetix E1"},
]

SLOTS = ["A1","A2","A3","A4","B1","B2","B3","B4"]

GROUP_SCHEDULE = [
    ("A1","A3"),("B1","B3"),
    ("A2","A4"),("B2","B4"),
    ("A1","A4"),("B1","B4"),
    ("A2","A3"),("B2","B3"),
    ("A1","A2"),("B1","B2"),
    ("A3","A4"),("B3","B4"),
]

TIMES_24 = [
    "14:10","14:25","14:40","14:55",
    "15:10","15:25","15:40","15:55",
    "16:10","16:25","16:40","16:55",
]

# ── Data builders ─────────────────────────────────────────────────
def build_empty_data():
    return {
        "phase": "setup",
        "teams": {slot: None for slot in SLOTS},
        "team_pool": TEAM_POOL,
        "matches": [],
        "active_match": None,
        "active_round": 0,
        "active_side": "home",
        "standings": {},
        "last_updated": datetime.now().isoformat(),
    }

def build_matches():
    matches = []
    for i,(h,a) in enumerate(GROUP_SCHEDULE):
        matches.append({
            "id": f"G{i+1:02d}", "stage": "group",
            "group": "A" if h.startswith("A") else "B",
            "home": h, "away": a,
            "time": TIMES_24[i], "date": "6月24日",
            "status": "pending", "penalties": [], "result": None,
        })
    for stage,label,time,date in [
        ("sf1","半决赛1 A组第1 vs B组第2","09:30","6月25日"),
        ("sf2","半决赛2 B组第1 vs A组第2","09:45","6月25日"),
        ("3rd","三四名决赛","10:15","6月25日"),
        ("final","决赛","10:45","6月25日"),
    ]:
        matches.append({
            "id": stage, "stage": stage, "group": None,
            "home": None, "away": None, "label": label,
            "time": time, "date": date,
            "status": "pending", "penalties": [], "result": None,
        })
    return matches

def build_standings(teams):
    return {slot: {
        "played":0,"wins":0,"losses":0,"points":0,
        "goals_for":0,"goals_against":0,
        "on_target":0,"celebrations":0,"celebration_score":0,"saves":0,
    } for slot in SLOTS if teams.get(slot)}

# ── Persistence ───────────────────────────────────────────────────
def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            return json.load(f)
    d = build_empty_data()
    save_data(d)
    return d

def save_data(d):
    d["last_updated"] = datetime.now().isoformat()
    with open(DATA_FILE,"w",encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)

# ── Game logic ────────────────────────────────────────────────────
def get_match(data, mid):
    return next((m for m in data["matches"] if m["id"]==mid), None)

def score_from_penalties(pens, side):
    return sum(1 for p in pens if p["side"]==side and p["goal"])

def on_target_count(pens, side):
    return sum(1 for p in pens if p["side"]==side and p["on_target"])

def celebration_count(pens, side):
    return sum(1 for p in pens if p["side"]==side and p.get("celebration"))

def celebration_score_sum(pens, side):
    return sum(p.get("celebration_score",0) for p in pens if p["side"]==side and p.get("celebration"))

def check_match_result(match):
    pens = match["penalties"]
    rounds_done_home = sum(1 for p in pens if p["side"]=="home")
    rounds_done_away = sum(1 for p in pens if p["side"]=="away")

    if rounds_done_home < 5 or rounds_done_away < 5:
        return False, None, ""

    hs5 = sum(1 for p in pens if p["side"]=="home" and p["round"]<=5 and p["goal"])
    as5 = sum(1 for p in pens if p["side"]=="away" and p["round"]<=5 and p["goal"])

    if hs5 != as5:
        return True, ("home" if hs5>as5 else "away"), "normal"

    if rounds_done_home <= 5 and rounds_done_away <= 5:
        return False, None, ""

    if rounds_done_home != rounds_done_away:
        return False, None, ""

    last_round = rounds_done_home
    extra_hs = sum(1 for p in pens if p["side"]=="home" and p["round"]==last_round and p["goal"])
    extra_as = sum(1 for p in pens if p["side"]=="away" and p["round"]==last_round and p["goal"])
    if extra_hs != extra_as:
        return True, ("home" if extra_hs>extra_as else "away"), "extra"

    if rounds_done_home >= 8:
        hot = on_target_count(pens,"home"); aot = on_target_count(pens,"away")
        if hot != aot:
            return True, ("home" if hot>aot else "away"), "on_target"
        hcn = celebration_count(pens,"home"); acn = celebration_count(pens,"away")
        if hcn != acn:
            return True, ("home" if hcn>acn else "away"), "celebration_count"
        hcs = celebration_score_sum(pens,"home"); acs = celebration_score_sum(pens,"away")
        if hcs != acs:
            return True, ("home" if hcs>acs else "away"), "celebration_score"
        return True, None, "draw_lots"

    return False, None, ""

def finalize_match(data, match, winner_side, method):
    pens = match["penalties"]
    hs = score_from_penalties(pens,"home")
    as_ = score_from_penalties(pens,"away")
    home_win = winner_side == "home"
    hw = match["home"]; aw = match["away"]
    match["result"] = {
        "winner": hw if home_win else aw,
        "loser":  aw if home_win else hw,
        "home_score": hs, "away_score": as_,
        "method": method,
        "home_on_target": on_target_count(pens,"home"),
        "away_on_target": on_target_count(pens,"away"),
    }
    match["status"] = "done"
    data["active_match"] = None
    if match["stage"] == "group":
        update_standings(data, match)
        recompute_group_rank(data)
    update_knockout_slots(data)

def update_standings(data, match):
    st = data["standings"]
    pens = match["penalties"]
    hw = match["home"]; aw = match["away"]
    hs = score_from_penalties(pens,"home")
    as_ = score_from_penalties(pens,"away")
    winner = match["result"]["winner"]

    for tid, my_score, opp_score, my_side, opp_side in [
        (hw, hs, as_, "home", "away"),
        (aw, as_, hs, "away", "home"),
    ]:
        if tid not in st:
            continue
        st[tid]["played"] += 1
        st[tid]["goals_for"]     += my_score
        st[tid]["goals_against"] += opp_score
        st[tid]["on_target"]     += on_target_count(pens, my_side)
        st[tid]["celebrations"]  += celebration_count(pens, my_side)
        st[tid]["celebration_score"] += celebration_score_sum(pens, my_side)
        st[tid]["saves"]         += sum(1 for p in pens if p["side"]==opp_side and not p["goal"])
        if tid == winner:
            st[tid]["wins"]   += 1
            st[tid]["points"] += 3
        else:
            st[tid]["losses"] += 1
            st[tid]["points"] += 1

def rank_key(st, tid):
    s = st[tid]
    return (
        -s["points"],
        -(s["goals_for"]-s["goals_against"]),
        -s["goals_for"],
        -s["on_target"],
        -s["celebrations"],
        -s["celebration_score"],
    )

def recompute_group_rank(data):
    st = data["standings"]
    for grp in ["A","B"]:
        members = [s for s in SLOTS if s.startswith(grp) and data["teams"].get(s)]
        ranked = sorted(members, key=lambda t: rank_key(st, t))
        for i,tid in enumerate(ranked):
            st[tid]["rank"] = i+1
            st[tid]["group"] = grp

def update_knockout_slots(data):
    st = data["standings"]

    def group_ranked(grp):
        members = [s for s in SLOTS if s.startswith(grp) and data["teams"].get(s)]
        # If any member has rank_manual set, use the stored rank field directly
        if any(st.get(s, {}).get("rank_manual") for s in members):
            return sorted(members, key=lambda t: st.get(t, {}).get("rank", 99))
        # Otherwise use rank_key (auto-computed from standings)
        played = sum(1 for m in data["matches"]
                     if m["stage"]=="group" and m["group"]==grp and m["status"]=="done")
        if played < 6:
            return None   # group not done yet
        return sorted(members, key=lambda t: rank_key(st, t))

    a_ranked = group_ranked("A")
    b_ranked = group_ranked("B")

    sf1 = get_match(data, "sf1"); sf2 = get_match(data, "sf2")

    # Fill sf slots as soon as each group is ready (independently)
    if a_ranked:
        sf1["home"] = a_ranked[0]
        sf2["away"] = a_ranked[1]
    if b_ranked:
        sf1["away"] = b_ranked[1]
        sf2["home"] = b_ranked[0]

    # Fill final/3rd after semis
    sf1_done = sf1["status"] == "done"
    sf2_done = sf2["status"] == "done"
    third = get_match(data, "3rd"); final = get_match(data, "final")
    if sf1_done:
        third["home"] = sf1["result"]["loser"]
        final["home"] = sf1["result"]["winner"]
    if sf2_done:
        third["away"] = sf2["result"]["loser"]
        final["away"] = sf2["result"]["winner"]

def emit_state(d):
    """Emit state with awards included so all clients get full data."""
    payload = dict(d)
    payload["awards"] = compute_awards(d)
    payload["team_pool"] = TEAM_POOL
    socketio.emit("state_update", payload)

def compute_awards(data):
    if data["phase"] == "setup":
        return {}
    pens_all = []
    for m in data["matches"]:
        if m["status"]=="done":
            for p in m["penalties"]:
                p2 = dict(p)
                p2["shooter_team"] = m[p["side"]]
                p2["keeper_team"]  = m["away" if p["side"]=="home" else "home"]
                pens_all.append(p2)

    goals = {}
    for p in pens_all:
        if p["goal"]:
            goals[p["shooter_team"]] = goals.get(p["shooter_team"],0)+1
    golden_boot = sorted(goals.items(), key=lambda x:-x[1])[:3] if goals else []

    saves = {}
    for p in pens_all:
        if not p["goal"]:
            saves[p["keeper_team"]] = saves.get(p["keeper_team"],0)+1
    golden_glove = sorted(saves.items(), key=lambda x:-x[1])[:3] if saves else []

    cel = [(p["shooter_team"], p.get("celebration_score",0))
           for p in pens_all if p.get("celebration")]
    best_cel = sorted(cel, key=lambda x:-x[1])[:3] if cel else []

    team_stats = {}
    for tid in [s for s in SLOTS if data["teams"].get(s)]:
        shots = [p for p in pens_all if p["shooter_team"]==tid]
        n = len(shots); g = sum(1 for p in shots if p["goal"]); ot = sum(1 for p in shots if p["on_target"])
        team_stats[tid] = {
            "shots": n, "goals": g, "on_target": ot,
            "goal_rate": round(g/n*100,1) if n else 0,
            "on_target_rate": round(ot/n*100,1) if n else 0,
        }
    return {"golden_boot": golden_boot, "golden_glove": golden_glove,
            "best_celebration": best_cel, "team_stats": team_stats}

# ── Routes ────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("operator.html")

@app.route("/display")
def display():
    return render_template("display.html")

@app.route("/awards")
def awards():
    return render_template("awards.html")

@app.route("/api/state")
def api_state():
    d = load_data()
    d["awards"] = compute_awards(d)
    d["team_pool"] = TEAM_POOL
    return jsonify(d)

@app.route("/api/assign_team", methods=["POST"])
def api_assign_team():
    """Assign a team from the pool to a slot (or clear with team_id=null)."""
    slot    = request.json.get("slot")
    team_id = request.json.get("team_id")   # int index into TEAM_POOL, or null
    if slot not in SLOTS:
        return jsonify({"error": "invalid slot"}), 400
    d = load_data()
    if d["phase"] != "setup":
        return jsonify({"error": "already confirmed"}), 400
    d["teams"][slot] = TEAM_POOL[team_id] if team_id is not None else None
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True})

@app.route("/api/confirm_setup", methods=["POST"])
def api_confirm_setup():
    """Lock in the grouping and generate the schedule."""
    d = load_data()
    if d["phase"] != "setup":
        return jsonify({"error": "already confirmed"}), 400
    # Validate all 8 slots filled
    missing = [s for s in SLOTS if not d["teams"].get(s)]
    if missing:
        return jsonify({"error": f"未分配的位置: {missing}"}), 400
    # Check no duplicates
    assigned = [json.dumps(d["teams"][s], ensure_ascii=False) for s in SLOTS]
    if len(set(assigned)) != 8:
        return jsonify({"error": "有重复的队伍分配"}), 400

    d["phase"] = "active"
    d["matches"] = build_matches()
    d["standings"] = build_standings(d["teams"])
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True})

@app.route("/api/random_draw", methods=["POST"])
def api_random_draw():
    """Randomly assign all 8 teams to slots (setup phase only)."""
    import random
    d = load_data()
    if d["phase"] != "setup":
        return jsonify({"error": "already confirmed"}), 400
    shuffled = random.sample(TEAM_POOL, len(TEAM_POOL))
    for slot, team in zip(SLOTS, shuffled):
        d["teams"][slot] = team
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True})

@app.route("/api/manual_match_result", methods=["POST"])
def api_manual_match_result():
    """Manually set winner for a draw_lots match."""
    mid        = request.json.get("match_id")
    winner_side = request.json.get("winner_side")   # "home" or "away"
    d = load_data()
    m = get_match(d, mid)
    if not m:
        return jsonify({"error": "match not found"}), 404
    if m["status"] != "draw_lots":
        return jsonify({"error": "比赛不是抽签状态"}), 400
    if winner_side not in ("home", "away"):
        return jsonify({"error": "winner_side must be home or away"}), 400
    m["status"] = "active"
    d["active_match"] = mid
    finalize_match(d, m, winner_side, "draw_lots")
    if m["stage"] == "group":
        recompute_group_rank(d)
        update_knockout_slots(d)
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True})

@app.route("/api/manual_group_rank", methods=["POST"])
def api_manual_group_rank():
    """Manually override the rank of a slot within its group.
    Body: { "group": "A", "ranked_slots": ["A2","A1","A3","A4"] }
    The order in ranked_slots determines rank 1..4.
    """
    grp          = request.json.get("group")        # "A" or "B"
    ranked_slots = request.json.get("ranked_slots") # ordered list of slots
    d = load_data()
    if d["phase"] != "active":
        return jsonify({"error": "not in active phase"}), 400
    if grp not in ("A","B"):
        return jsonify({"error": "group must be A or B"}), 400
    expected = sorted([s for s in SLOTS if s.startswith(grp)])
    if sorted(ranked_slots) != expected:
        return jsonify({"error": f"ranked_slots must contain exactly {expected}"}), 400
    st = d["standings"]
    for i, slot in enumerate(ranked_slots):
        if slot in st:
            st[slot]["rank"]  = i + 1
            st[slot]["group"] = grp
            st[slot]["rank_manual"] = True   # flag so UI can show it was manually set
    update_knockout_slots(d)
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True})

@app.route("/api/admin/fix_brackets", methods=["POST"])
def api_admin_fix_brackets():
    """Re-run update_knockout_slots on current data to fix stale bracket state."""
    password = request.json.get("password", "")
    if password != ADMIN_PASSWORD:
        return jsonify({"error": "密码错误"}), 403
    d = load_data()
    update_knockout_slots(d)
    save_data(d)
    emit_state(d)
    third = get_match(d, "3rd")
    final = get_match(d, "final")
    return jsonify({
        "ok": True,
        "3rd": {"home": third["home"], "away": third["away"]},
        "final": {"home": final["home"], "away": final["away"]},
    })


def api_reset_setup():
    """Go back to setup phase (only if no match has started)."""
    d = load_data()
    any_started = any(m["status"] != "pending" for m in d.get("matches", []))
    if any_started:
        return jsonify({"error": "比赛已经开始，无法重置分组"}), 400
    d = build_empty_data()
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True})

ADMIN_PASSWORD = "penalty2026admin"
BACKUP_FILE = os.path.join(os.path.dirname(__file__), 'data_backup.json')

@app.route("/admin")
def admin_page():
    return render_template("admin.html")

@app.route("/api/admin/reset", methods=["POST"])
def api_admin_reset():
    password = request.json.get("password", "")
    if password != ADMIN_PASSWORD:
        return jsonify({"error": "密码错误"}), 403
    # Soft delete: backup current data first
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            current = f.read()
        with open(BACKUP_FILE, "w", encoding="utf-8") as f:
            f.write(current)
    d = build_empty_data()
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True, "message": "数据已重置，原数据已备份到 data_backup.json"})

@app.route("/api/admin/restore", methods=["POST"])
def api_admin_restore():
    password = request.json.get("password", "")
    if password != ADMIN_PASSWORD:
        return jsonify({"error": "密码错误"}), 403
    if not os.path.exists(BACKUP_FILE):
        return jsonify({"error": "没有找到备份文件"}), 404
    with open(BACKUP_FILE, encoding="utf-8") as f:
        backup = json.load(f)
    save_data(backup)
    emit_state(backup)
    return jsonify({"ok": True, "message": "已从备份恢复数据"})

@app.route("/api/admin/status", methods=["POST"])
def api_admin_status():
    password = request.json.get("password", "")
    if password != ADMIN_PASSWORD:
        return jsonify({"error": "密码错误"}), 403
    d = load_data()
    has_backup = os.path.exists(BACKUP_FILE)
    backup_time = None
    if has_backup:
        backup_time = datetime.fromtimestamp(os.path.getmtime(BACKUP_FILE)).strftime("%Y-%m-%d %H:%M:%S")
    matches_done = sum(1 for m in d.get("matches", []) if m["status"] == "done")
    matches_total = len([m for m in d.get("matches", []) if m["stage"] == "group"])
    return jsonify({
        "ok": True,
        "phase": d.get("phase"),
        "matches_done": matches_done,
        "matches_total": matches_total,
        "has_backup": has_backup,
        "backup_time": backup_time,
    })

@app.route("/api/finish_early", methods=["POST"])
def api_finish_early():
    """Finish a match early when the result is mathematically decided."""
    mid = request.json.get("match_id")
    d = load_data()
    m = get_match(d, mid)
    if not m:
        return jsonify({"error": "match not found"}), 404
    if m["status"] != "active":
        return jsonify({"error": "比赛未在进行中"}), 400

    pens = m["penalties"]
    hs = sum(1 for p in pens if p["side"] == "home" and p["goal"])
    as_ = sum(1 for p in pens if p["side"] == "away" and p["goal"])
    if hs == as_:
        return jsonify({"error": "当前比分相同，无法提前结束"}), 400

    winner_side = "home" if hs > as_ else "away"
    finalize_match(d, m, winner_side, "early_finish")
    save_data(d)
    emit_state(d)
    return jsonify({"ok": True, "winner_side": winner_side})

@app.route("/api/start_match", methods=["POST"])
def api_start_match():
    mid = request.json["match_id"]
    d = load_data()
    m = get_match(d, mid)
    if not m: return jsonify({"error":"not found"}),404
    m["status"] = "active"
    m["penalties"] = []
    d["active_match"] = mid
    d["active_round"] = 1
    d["active_side"] = "home"
    save_data(d)
    emit_state(d)
    return jsonify({"ok":True})

@app.route("/api/record_penalty", methods=["POST"])
def api_record_penalty():
    body = request.json
    d = load_data()
    mid = d.get("active_match")
    if not mid: return jsonify({"error":"no active match"}),400
    m = get_match(d, mid)
    pens = m["penalties"]
    side = d["active_side"]
    rnd  = d["active_round"]

    record = {
        "round": rnd, "side": side,
        "goal": bool(body.get("goal")),
        "on_target": bool(body.get("on_target")),
        "celebration": bool(body.get("celebration")),
        "celebration_score": int(body.get("celebration_score",0)),
        "keeper_save": bool(body.get("keeper_save")),
        "keeper_celebration": bool(body.get("keeper_celebration")),
        "ts": datetime.now().isoformat(),
    }
    pens.append(record)

    if side == "home":
        d["active_side"] = "away"
    else:
        d["active_side"] = "home"
        d["active_round"] = rnd + 1

    done, winner_side, method = check_match_result(m)
    if done:
        if winner_side:
            finalize_match(d, m, winner_side, method)
        else:
            m["status"] = "draw_lots"
            d["active_match"] = None

    save_data(d)
    emit_state(d)
    return jsonify({"ok":True, "done":done, "winner_side":winner_side, "method":method})

@app.route("/api/undo_penalty", methods=["POST"])
def api_undo_penalty():
    d = load_data()
    mid = d.get("active_match")
    if not mid: return jsonify({"error":"no active"}),400
    m = get_match(d, mid)
    if m["penalties"]:
        m["penalties"].pop()
        pens = m["penalties"]
        hc = sum(1 for p in pens if p["side"]=="home")
        ac = sum(1 for p in pens if p["side"]=="away")
        if hc == ac:
            d["active_side"] = "home"; d["active_round"] = hc+1
        else:
            d["active_side"] = "away"; d["active_round"] = hc
    save_data(d)
    emit_state(d)
    return jsonify({"ok":True})

if __name__ == "__main__":
    print("Starting Penalty Shootout Management System")
    print("Operator:   http://localhost:5000/")
    print("Big Screen: http://localhost:5000/display")
    print("Awards:     http://localhost:5000/awards")
    socketio.run(app, host="0.0.0.0", port=5000, debug=False, allow_unsafe_werkzeug=True)
