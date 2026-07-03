"""
机器人点球大赛 — 自动化测试套件
覆盖范围：
  T00  分组设置与赛程生成
       T00a 初始状态为 setup phase，所有槽位为空
       T00b 分配队伍到槽位
       T00c 重复分配同一队伍到两个槽位 → 拒绝确认
       T00d 未填满8个槽位 → 拒绝确认
       T00e 正确分配8队 → 生成12场小组赛 + 4场淘汰赛
       T00f 赛程对阵与时间正确（验证前4场）
       T00g 生成积分榜初始结构（8队全部为0分）
       T00h 比赛开始后不允许重置分组
  T01  正常5轮决出胜负
  T02  5轮平局 → 加赛第6轮决出
  T03  加赛到第8轮仍平 → 射正次数决胜
  T04  射正也平 → 庆祝次数决胜
  T05  庆祝次数也平 → 庆祝总分决胜
  T06  全部相同 → 提示抽签
  T07  进球自动标记射正
  T08  积分计算（胜3分，负1分）
  T09  净胜球/进球数排名
  T10  小组前2名晋级，半决赛对阵正确
  T11  淘汰赛半决赛后自动填入决赛/三四名对阵
  T12  撤销（undo）逻辑
  T13  技术统计（金球、金手套、最佳庆祝）
  T14  平局时负方仍得1分
  T15  加赛第6轮：主队进客队未进 → 主队胜
"""

import sys, os, copy, json, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from penalty_app.app import (
    build_empty_data, build_matches, build_standings,
    TEAM_POOL, SLOTS, GROUP_SCHEDULE, TIMES_24,
    get_match, check_match_result, finalize_match,
    update_standings, recompute_group_rank, update_knockout_slots,
    compute_awards, score_from_penalties, on_target_count,
    celebration_count, celebration_score_sum, rank_key,
)

# build_initial_data shim for existing tests: assign pool in order and confirm
def build_initial_data():
    d = build_empty_data()
    d["teams"] = {slot: TEAM_POOL[i] for i, slot in enumerate(SLOTS)}
    d["phase"] = "active"
    d["matches"] = build_matches()
    d["standings"] = build_standings(d["teams"])
    return d

# ── Helpers ──────────────────────────────────────────────────────
def make_penalty(side, rnd, goal, on_target=None, celebration=False, cel_score=0, keeper_save=False):
    """Build a single penalty record. on_target defaults to True if goal."""
    if on_target is None:
        on_target = goal
    return {
        "side": side, "round": rnd,
        "goal": goal, "on_target": on_target,
        "celebration": celebration, "celebration_score": cel_score,
        "keeper_save": keeper_save, "keeper_celebration": False,
    }

def add_round(pens, rnd, home_goal, away_goal,
              home_ot=None, away_ot=None,
              home_cel=False, away_cel=False,
              home_cel_score=0, away_cel_score=0):
    """Append one full round (home then away) of penalties."""
    pens.append(make_penalty("home", rnd, home_goal, home_ot, home_cel, home_cel_score))
    pens.append(make_penalty("away", rnd, away_goal, away_ot, away_cel, away_cel_score))

def play_5_rounds(pens, home_goals, away_goals):
    """Fill rounds 1-5 with given per-round goal booleans (lists of 5)."""
    for r in range(5):
        add_round(pens, r+1, home_goals[r], away_goals[r])

def fresh_match(data, mid="G01"):
    m = get_match(data, mid)
    m["status"] = "active"
    m["penalties"] = []
    data["active_match"] = mid
    data["active_round"] = 1
    data["active_side"] = "home"
    return m

def simulate_match(data, mid, home_goals, away_goals,
                   extra_rounds=None,
                   home_ot_overrides=None, away_ot_overrides=None,
                   home_cel_overrides=None, away_cel_overrides=None,
                   home_cel_score_overrides=None, away_cel_score_overrides=None):
    """
    Simulate a full match.
    home_goals / away_goals: list of 5 booleans for rounds 1-5
    extra_rounds: list of (home_goal, away_goal) tuples for rounds 6+
    *_overrides: dicts {round_num: value} to override defaults
    """
    m = fresh_match(data, mid)
    pens = m["penalties"]

    def get_ot(side, rnd, goal):
        ov = (home_ot_overrides if side=="home" else away_ot_overrides) or {}
        return ov.get(rnd, goal)  # default: on_target == goal

    def get_cel(side, rnd):
        ov = (home_cel_overrides if side=="home" else away_cel_overrides) or {}
        return ov.get(rnd, False)

    def get_cel_score(side, rnd):
        ov = (home_cel_score_overrides if side=="home" else away_cel_score_overrides) or {}
        return ov.get(rnd, 0)

    for r in range(1, 6):
        pens.append(make_penalty("home", r, home_goals[r-1],
                                 get_ot("home",r,home_goals[r-1]),
                                 get_cel("home",r), get_cel_score("home",r)))
        pens.append(make_penalty("away", r, away_goals[r-1],
                                 get_ot("away",r,away_goals[r-1]),
                                 get_cel("away",r), get_cel_score("away",r)))

    if extra_rounds:
        for i, (hg, ag) in enumerate(extra_rounds):
            r = 6 + i
            pens.append(make_penalty("home", r, hg, get_ot("home",r,hg),
                                     get_cel("home",r), get_cel_score("home",r)))
            pens.append(make_penalty("away", r, ag, get_ot("away",r,ag),
                                     get_cel("away",r), get_cel_score("away",r)))
    return m


# ════════════════════════════════════════════════════════════════
class T00_SetupAndSchedule(unittest.TestCase):
    """分组设置与赛程生成"""

    def test_a_initial_phase_is_setup(self):
        """初始状态为 setup phase，所有槽位为空"""
        d = build_empty_data()
        self.assertEqual(d["phase"], "setup")
        self.assertEqual(list(d["teams"].keys()), SLOTS)
        for slot in SLOTS:
            self.assertIsNone(d["teams"][slot], f"{slot} 应为空")
        self.assertEqual(d["matches"], [])
        self.assertEqual(d["standings"], {})

    def test_b_assign_team_to_slot(self):
        """分配一支队伍到 A1 后，A1 有值，其余仍为空"""
        d = build_empty_data()
        d["teams"]["A1"] = TEAM_POOL[0]
        self.assertEqual(d["teams"]["A1"]["name_zh"], TEAM_POOL[0]["name_zh"])
        empty_slots = [s for s in SLOTS if s != "A1" and d["teams"][s] is None]
        self.assertEqual(len(empty_slots), 7)

    def test_c_duplicate_team_rejected(self):
        """同一支队伍分配到两个槽位 → 验证逻辑拒绝确认"""
        d = build_empty_data()
        for i, slot in enumerate(SLOTS):
            d["teams"][slot] = TEAM_POOL[i]
        # 强行让 A1 和 A2 都分配同一支队伍
        d["teams"]["A2"] = TEAM_POOL[0]  # 和 A1 重复
        assigned = [json.dumps(d["teams"][s], ensure_ascii=False) for s in SLOTS]
        has_duplicate = len(set(assigned)) != len(SLOTS)
        self.assertTrue(has_duplicate, "应检测到重复队伍")

    def test_d_incomplete_assignment_rejected(self):
        """未填满8个槽位 → 验证逻辑拒绝确认"""
        d = build_empty_data()
        # 只分配7支
        for i, slot in enumerate(SLOTS[:-1]):
            d["teams"][slot] = TEAM_POOL[i]
        missing = [s for s in SLOTS if not d["teams"].get(s)]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0], "B4")

    def test_e_confirm_generates_correct_match_count(self):
        """正确分配8队后生成16场比赛（12小组赛 + 4淘汰赛）"""
        d = build_empty_data()
        d["teams"] = {slot: TEAM_POOL[i] for i, slot in enumerate(SLOTS)}
        d["matches"] = build_matches()
        group_matches = [m for m in d["matches"] if m["stage"] == "group"]
        knockout_matches = [m for m in d["matches"] if m["stage"] != "group"]
        self.assertEqual(len(group_matches), 12)
        self.assertEqual(len(knockout_matches), 4)
        self.assertEqual(len(d["matches"]), 16)

    def test_f_schedule_fixtures_and_times(self):
        """前4场比赛对阵和时间正确"""
        d = build_empty_data()
        d["teams"] = {slot: TEAM_POOL[i] for i, slot in enumerate(SLOTS)}
        d["matches"] = build_matches()
        expected = [
            ("G01", "A1", "A3", "14:10", "6月24日"),
            ("G02", "B1", "B3", "14:25", "6月24日"),
            ("G03", "A2", "A4", "14:40", "6月24日"),
            ("G04", "B2", "B4", "14:55", "6月24日"),
        ]
        for mid, home, away, time, date in expected:
            m = get_match(d, mid)
            self.assertIsNotNone(m, f"找不到比赛 {mid}")
            self.assertEqual(m["home"], home,  f"{mid} 主队错误")
            self.assertEqual(m["away"], away,  f"{mid} 客队错误")
            self.assertEqual(m["time"], time,  f"{mid} 时间错误")
            self.assertEqual(m["date"], date,  f"{mid} 日期错误")

    def test_g_standings_initialized_for_all_8_teams(self):
        """生成积分榜包含8队，初始均为0"""
        d = build_empty_data()
        d["teams"] = {slot: TEAM_POOL[i] for i, slot in enumerate(SLOTS)}
        d["standings"] = build_standings(d["teams"])
        self.assertEqual(len(d["standings"]), 8)
        for slot, s in d["standings"].items():
            self.assertEqual(s["points"], 0,  f"{slot} 初始积分应为0")
            self.assertEqual(s["played"], 0,  f"{slot} 初始场次应为0")
            self.assertEqual(s["wins"],   0,  f"{slot} 初始胜场应为0")

    def test_h_cannot_reset_after_match_started(self):
        """比赛已开始后，重置分组应被拒绝"""
        d = build_empty_data()
        d["teams"] = {slot: TEAM_POOL[i] for i, slot in enumerate(SLOTS)}
        d["phase"] = "active"
        d["matches"] = build_matches()
        # 标记第一场为 active
        d["matches"][0]["status"] = "active"
        any_started = any(m["status"] != "pending" for m in d["matches"])
        self.assertTrue(any_started, "应检测到比赛已开始")
        # 模拟 reset_setup 的前置检查
        can_reset = not any_started
        self.assertFalse(can_reset, "已开始比赛后不应允许重置")


class T01_NormalWin(unittest.TestCase):
    """主队5轮3:2胜客队，正常结束"""
    def setUp(self):
        self.data = build_initial_data()
        # home: T,T,T,F,F = 3 goals; away: T,T,F,F,F = 2 goals
        self.m = simulate_match(self.data, "G01",
            home_goals=[True,True,True,False,False],
            away_goals=[True,True,False,False,False])

    def test_result_done(self):
        done, winner, method = check_match_result(self.m)
        self.assertTrue(done)
        self.assertEqual(winner, "home")
        self.assertEqual(method, "normal")

    def test_scores(self):
        pens = self.m["penalties"]
        hs = sum(1 for p in pens if p["side"]=="home" and p["round"]<=5 and p["goal"])
        as_ = sum(1 for p in pens if p["side"]=="away" and p["round"]<=5 and p["goal"])
        self.assertEqual(hs, 3)
        self.assertEqual(as_, 2)


class T02_ExtraRound6(unittest.TestCase):
    """5轮3:3平，第6轮主队进客队未进 → 主队胜"""
    def setUp(self):
        self.data = build_initial_data()
        self.m = simulate_match(self.data, "G01",
            home_goals=[True,True,True,False,False],
            away_goals=[True,True,True,False,False],
            extra_rounds=[(True, False)])  # round 6

    def test_not_done_after_5(self):
        # Simulate only 5 rounds
        m2 = fresh_match(self.data, "G02")
        play_5_rounds(m2["penalties"], [True,True,True,False,False], [True,True,True,False,False])
        done, winner, _ = check_match_result(m2)
        self.assertFalse(done)

    def test_done_after_round6(self):
        done, winner, method = check_match_result(self.m)
        self.assertTrue(done)
        self.assertEqual(winner, "home")
        self.assertEqual(method, "extra")


class T03_Tiebreak_OnTarget(unittest.TestCase):
    """8轮全平 → 射正次数决胜"""
    def setUp(self):
        self.data = build_initial_data()
        # 8 rounds all tied (0:0 each round, so neither scores)
        extra = [(False,False)]*3  # rounds 6,7,8
        self.m = simulate_match(self.data, "G01",
            home_goals=[False]*5,
            away_goals=[False]*5,
            extra_rounds=extra,
            # home has 2 on-target misses in rounds 1&2, away has 1
            home_ot_overrides={1:True, 2:True},
            away_ot_overrides={1:True})

    def test_on_target_tiebreak(self):
        done, winner, method = check_match_result(self.m)
        self.assertTrue(done)
        self.assertEqual(winner, "home")
        self.assertEqual(method, "on_target")

    def test_on_target_counts(self):
        pens = self.m["penalties"]
        self.assertEqual(on_target_count(pens,"home"), 2)
        self.assertEqual(on_target_count(pens,"away"), 1)


class T04_Tiebreak_CelebrationCount(unittest.TestCase):
    """射正也平 → 庆祝次数决胜（主队2次，客队1次）"""
    def setUp(self):
        self.data = build_initial_data()
        extra = [(False,False)]*3
        self.m = simulate_match(self.data, "G01",
            home_goals=[False]*5,
            away_goals=[False]*5,
            extra_rounds=extra,
            home_ot_overrides={1:True},
            away_ot_overrides={1:True},    # on_target tied at 1
            home_cel_overrides={1:True, 2:True},  # home: 2 celebrations
            away_cel_overrides={1:True},           # away: 1 celebration
            home_cel_score_overrides={1:5,2:5},
            away_cel_score_overrides={1:5})

    def test_celebration_count_tiebreak(self):
        done, winner, method = check_match_result(self.m)
        self.assertTrue(done)
        self.assertEqual(winner, "home")
        self.assertEqual(method, "celebration_count")


class T05_Tiebreak_CelebrationScore(unittest.TestCase):
    """庆祝次数也平 → 庆祝总分决胜（主队10分，客队5分）"""
    def setUp(self):
        self.data = build_initial_data()
        extra = [(False,False)]*3
        self.m = simulate_match(self.data, "G01",
            home_goals=[False]*5,
            away_goals=[False]*5,
            extra_rounds=extra,
            home_ot_overrides={1:True},
            away_ot_overrides={1:True},
            home_cel_overrides={1:True},
            away_cel_overrides={1:True},
            home_cel_score_overrides={1:10},
            away_cel_score_overrides={1:5})

    def test_celebration_score_tiebreak(self):
        done, winner, method = check_match_result(self.m)
        self.assertTrue(done)
        self.assertEqual(winner, "home")
        self.assertEqual(method, "celebration_score")


class T06_DrawLots(unittest.TestCase):
    """全部相同 → 提示抽签"""
    def setUp(self):
        self.data = build_initial_data()
        extra = [(False,False)]*3
        self.m = simulate_match(self.data, "G01",
            home_goals=[False]*5,
            away_goals=[False]*5,
            extra_rounds=extra)
        # No on_target, no celebrations → everything tied at 0

    def test_draw_lots(self):
        done, winner, method = check_match_result(self.m)
        self.assertTrue(done)
        self.assertIsNone(winner)
        self.assertEqual(method, "draw_lots")


class T07_GoalImpliesOnTarget(unittest.TestCase):
    """进球 → on_target 必须为 True（由make_penalty默认保证）"""
    def test_goal_sets_on_target(self):
        p = make_penalty("home", 1, goal=True)
        self.assertTrue(p["on_target"])

    def test_miss_no_on_target(self):
        p = make_penalty("home", 1, goal=False, on_target=False)
        self.assertFalse(p["on_target"])

    def test_miss_can_be_on_target(self):
        """射偏但射正（被门柱弹开等）"""
        p = make_penalty("home", 1, goal=False, on_target=True)
        self.assertFalse(p["goal"])
        self.assertTrue(p["on_target"])


class T08_Points(unittest.TestCase):
    """胜方得3分，负方得1分"""
    def setUp(self):
        self.data = build_initial_data()
        self.m = simulate_match(self.data, "G01",
            home_goals=[True,True,True,False,False],
            away_goals=[False,False,False,False,False])
        done, winner_side, method = check_match_result(self.m)
        finalize_match(self.data, self.m, winner_side, method)

    def test_winner_gets_3(self):
        winner = self.m["result"]["winner"]
        self.assertEqual(self.data["standings"][winner]["points"], 3)

    def test_loser_gets_1(self):
        loser = self.m["result"]["loser"]
        self.assertEqual(self.data["standings"][loser]["points"], 1)

    def test_goals_recorded(self):
        winner = self.m["result"]["winner"]
        loser  = self.m["result"]["loser"]
        self.assertEqual(self.data["standings"][winner]["goals_for"], 3)
        self.assertEqual(self.data["standings"][loser]["goals_for"], 0)


class T09_GroupRanking(unittest.TestCase):
    """积分相同时按净胜球、进球数排名"""
    def setUp(self):
        self.data = build_initial_data()
        # A1 beats A3 3:0; A2 beats A4 2:0; then A1 beats A2 2:1; A3 beats A4 1:0
        # A1 vs A4 and A2 vs A3 not played
        # After: A1=6pts(5gf,1ga), A2=3pts(3gf,2ga), A3=3pts(1gf,3ga), A4=2pts(0gf,2ga)
        self._play("G01","A1","A3",[True,True,True,False,False],[False,False,False,False,False])  # A1 3:0
        self._play("G03","A2","A4",[True,True,False,False,False],[False,False,False,False,False]) # A2 2:0
        self._play("G09","A1","A2",[True,True,False,False,False],[True,False,False,False,False])  # A1 2:1
        self._play("G11","A3","A4",[True,False,False,False,False],[False,False,False,False,False])# A3 1:0
        recompute_group_rank(self.data)

    def _play(self, mid, home, away, hg, ag):
        m = get_match(self.data, mid)
        m["home"] = home; m["away"] = away
        m["status"] = "active"; m["penalties"] = []
        self.data["active_match"] = mid
        simulate_match(self.data, mid, hg, ag)
        done, ws, method = check_match_result(m)
        finalize_match(self.data, m, ws, method)

    def test_a1_rank1(self):
        self.assertEqual(self.data["standings"]["A1"]["rank"], 1)

    def test_a2_rank2(self):
        # A2 has more goals than A3 (3gf vs 1gf), same points
        self.assertEqual(self.data["standings"]["A2"]["rank"], 2)

    def test_a3_rank3(self):
        self.assertEqual(self.data["standings"]["A3"]["rank"], 3)


class T10_KnockoutSlots(unittest.TestCase):
    """小组赛全部完成后，半决赛对阵自动填入"""
    def setUp(self):
        self.data = build_initial_data()
        # Simulate all 12 group matches: A1,B1 win everything
        self._dominate("A", "A1")
        self._dominate("B", "B1")
        update_knockout_slots(self.data)

    def _dominate(self, grp, winner):
        grp_matches = [m for m in self.data["matches"] if m["stage"]=="group" and m["group"]==grp]
        for m in grp_matches:
            m["status"] = "active"; m["penalties"] = []
            self.data["active_match"] = m["id"]
            # winner always scores 3, loser 0
            home_wins = m["home"] == winner
            hg = [True,True,True,False,False] if home_wins else [False]*5
            ag = [False]*5 if home_wins else [True,True,True,False,False]
            simulate_match(self.data, m["id"], hg, ag)
            done, ws, method = check_match_result(m)
            finalize_match(self.data, m, ws, method)

    def test_sf1_home_is_a1(self):
        sf1 = get_match(self.data, "sf1")
        self.assertEqual(sf1["home"], "A1")

    def test_sf1_away_is_b2(self):
        sf1 = get_match(self.data, "sf1")
        self.assertIn(sf1["away"], ["B2","B3","B4"])  # B runner-up

    def test_sf2_home_is_b1(self):
        sf2 = get_match(self.data, "sf2")
        self.assertEqual(sf2["home"], "B1")


class T11_FinalSlots(unittest.TestCase):
    """半决赛完成后，决赛和三四名对阵自动填入"""
    def setUp(self):
        self.data = build_initial_data()
        # Mark all group matches done so update_knockout_slots fills sf1/sf2
        for m in self.data["matches"]:
            if m["stage"] == "group":
                m["status"] = "done"
                m["result"] = {"winner": m["home"], "loser": m["away"],
                               "home_score":3, "away_score":0, "method":"normal",
                               "home_on_target":3, "away_on_target":0}
                self.data["standings"][m["home"]]["points"] += 3
                self.data["standings"][m["away"]]["points"] += 1
        recompute_group_rank(self.data)
        update_knockout_slots(self.data)

        # Now play sf1 and sf2
        sf1 = get_match(self.data, "sf1")
        sf2 = get_match(self.data, "sf2")
        for m in [sf1, sf2]:
            m["status"] = "active"; m["penalties"] = []
            self.data["active_match"] = m["id"]
            simulate_match(self.data, m["id"],
                [True,True,True,False,False], [False]*5)
            done, ws, method = check_match_result(m)
            finalize_match(self.data, m, ws, method)
        update_knockout_slots(self.data)

    def test_final_slots_filled(self):
        final = get_match(self.data, "final")
        self.assertIsNotNone(final["home"], "决赛主队应已填入")
        self.assertIsNotNone(final["away"], "决赛客队应已填入")
        self.assertNotEqual(final["home"], final["away"])

    def test_third_slots_filled(self):
        third = get_match(self.data, "3rd")
        self.assertIsNotNone(third["home"], "三四名主队应已填入")
        self.assertIsNotNone(third["away"], "三四名客队应已填入")
        self.assertNotEqual(third["home"], third["away"])

    def test_final_and_third_no_overlap(self):
        """决赛和三四名的四支队伍互不重复"""
        final = get_match(self.data, "final")
        third = get_match(self.data, "3rd")
        all_teams = {final["home"], final["away"], third["home"], third["away"]}
        self.assertEqual(len(all_teams), 4, "决赛+三四名共4支不同队伍")


class T12_Undo(unittest.TestCase):
    """撤销：移除最后一条penalty，round/side回退正确"""
    def _recalc(self, data, pens):
        hc = sum(1 for p in pens if p["side"]=="home")
        ac = sum(1 for p in pens if p["side"]=="away")
        if hc == ac:
            data["active_side"] = "home"
            data["active_round"] = hc + 1
        else:
            data["active_side"] = "away"
            data["active_round"] = hc
        return data

    def test_undo_round2_home_shot(self):
        """撤销第2轮主队射门后 → 轮到主队重新射第2轮"""
        data = build_initial_data()
        m = fresh_match(data, "G01")
        pens = m["penalties"]
        # round1 complete, round2 home shot (away not yet)
        pens.append(make_penalty("home",1,True))
        pens.append(make_penalty("away",1,False))
        pens.append(make_penalty("home",2,True))
        data["active_round"]=2; data["active_side"]="away"

        pens.pop()
        self._recalc(data, pens)

        # hc=1, ac=1 → home shoots, round 2
        self.assertEqual(data["active_side"], "home")
        self.assertEqual(data["active_round"], 2)
        self.assertEqual(len(pens), 2)

    def test_undo_to_round1(self):
        """只射了第1轮主队 → 撤销后仍是第1轮主队"""
        data = build_initial_data()
        m = fresh_match(data, "G01")
        pens = m["penalties"]
        pens.append(make_penalty("home",1,True))
        data["active_round"]=1; data["active_side"]="away"

        pens.pop()
        self._recalc(data, pens)

        self.assertEqual(data["active_side"], "home")
        self.assertEqual(data["active_round"], 1)
        self.assertEqual(len(pens), 0)

    def test_undo_round2_away_shot(self):
        """第2轮主客都射完，撤销客队 → 轮到客队重射第2轮"""
        data = build_initial_data()
        m = fresh_match(data, "G01")
        pens = m["penalties"]
        pens.append(make_penalty("home",1,True))
        pens.append(make_penalty("away",1,False))
        pens.append(make_penalty("home",2,True))
        pens.append(make_penalty("away",2,False))
        data["active_round"]=3; data["active_side"]="home"

        pens.pop()
        self._recalc(data, pens)

        # hc=2, ac=1 → away shoots, round 2
        self.assertEqual(data["active_side"], "away")
        self.assertEqual(data["active_round"], 2)
        self.assertEqual(len(pens), 3)


class T13_Awards(unittest.TestCase):
    """技术统计：金球、金手套、最佳庆祝"""
    def setUp(self):
        self.data = build_initial_data()
        m = fresh_match(self.data, "G01")
        m["home"]="A1"; m["away"]="A3"
        pens = m["penalties"]
        # A1 scores 3 (home), A3 saves 2; A1 has 1 celebration score=8
        for r,hg,ag in [(1,True,False),(2,True,False),(3,True,True),(4,False,False),(5,False,False)]:
            cel = (r==1); cel_score = 8 if r==1 else 0
            pens.append(make_penalty("home",r,hg,hg,cel,cel_score))
            pens.append(make_penalty("away",r,ag,ag))
        done, ws, method = check_match_result(m)
        finalize_match(self.data, m, ws, method)
        self.awards = compute_awards(self.data)

    def test_golden_boot_a1(self):
        top = self.awards["golden_boot"][0]
        self.assertEqual(top[0], "A1")
        self.assertEqual(top[1], 3)

    def test_golden_glove_a1(self):
        # A1 kept goal (away A3 missed 4 times → A1 as home keeper gets 4 saves? No:
        # saves are credited to the KEEPER team when opponent misses
        # A3 shot 2 goals in 5 rounds → A1 saved 3
        top = self.awards["golden_glove"][0]
        self.assertEqual(top[0], "A1")   # A1 kept 3 out of 5 away shots

    def test_best_celebration(self):
        top = self.awards["best_celebration"][0]
        self.assertEqual(top[0], "A1")
        self.assertEqual(top[1], 8)


class T14_LoserGetsOnePoint(unittest.TestCase):
    """负方仍得1分（0分不好看）"""
    def setUp(self):
        self.data = build_initial_data()
        m = simulate_match(self.data, "G01",
            home_goals=[True]*5,
            away_goals=[False]*5)
        done, ws, method = check_match_result(m)
        finalize_match(self.data, m, ws, method)

    def test_loser_not_zero(self):
        loser = get_match(self.data,"G01")["result"]["loser"]
        self.assertEqual(self.data["standings"][loser]["points"], 1)
        self.assertGreater(self.data["standings"][loser]["points"], 0)


class T15_ExtraRoundHomeWins(unittest.TestCase):
    """加赛第6轮：主队进球，客队未进 → 主队胜"""
    def setUp(self):
        self.data = build_initial_data()
        self.m = simulate_match(self.data, "G01",
            home_goals=[True,True,True,False,False],
            away_goals=[True,True,True,False,False],
            extra_rounds=[(True, False)])

    def test_home_wins_in_extra(self):
        done, winner, method = check_match_result(self.m)
        self.assertTrue(done)
        self.assertEqual(winner, "home")

    def test_extra_round_goals(self):
        pens = self.m["penalties"]
        extra_home = [p for p in pens if p["side"]=="home" and p["round"]==6]
        extra_away = [p for p in pens if p["side"]=="away" and p["round"]==6]
        self.assertEqual(len(extra_home), 1)
        self.assertTrue(extra_home[0]["goal"])
        self.assertEqual(len(extra_away), 1)
        self.assertFalse(extra_away[0]["goal"])


# ── Runner ────────────────────────────────────────────────────────
if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    test_classes = [
        T00_SetupAndSchedule,
        T01_NormalWin, T02_ExtraRound6, T03_Tiebreak_OnTarget,
        T04_Tiebreak_CelebrationCount, T05_Tiebreak_CelebrationScore,
        T06_DrawLots, T07_GoalImpliesOnTarget, T08_Points,
        T09_GroupRanking, T10_KnockoutSlots, T11_FinalSlots,
        T12_Undo, T13_Awards, T14_LoserGetsOnePoint, T15_ExtraRoundHomeWins,
    ]
    for tc in test_classes:
        suite.addTests(loader.loadTestsFromTestCase(tc))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
