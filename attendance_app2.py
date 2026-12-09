import streamlit as st
import json
import os
import math
import base64
from datetime import date, datetime, timedelta

DATA_FILE = "attendance_data.json"
DAYS_OF_WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DURATIONS = ["1 day", "1 week", "1 month", "forever"]


def set_background(image_path):
    if not os.path.exists(image_path):
        return
    ext = os.path.splitext(image_path)[1].lower().lstrip(".")
    mime = "webp" if ext == "webp" else ("jpeg" if ext in ("jpg", "jpeg") else "png")
    with open(image_path, "rb") as f:
        encoded = base64.b64encode(f.read()).decode()
    st.markdown(
        f"""
        <style>
        .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {{
            background-color: transparent !important;
        }}
        .stApp {{
            background-image: linear-gradient(rgba(15, 23, 42, 0.78), rgba(15, 23, 42, 0.78)),
                              url("data:image/{mime};base64,{encoded}");
            background-size: cover;
            background-position: center;
            background-attachment: fixed;
        }}
        section[data-testid="stSidebar"] {{
            background-color: rgba(15, 23, 42, 0.72) !important;
            backdrop-filter: blur(10px);
        }}
        div[data-testid="stVerticalBlockBorder"] {{
            background-color: rgba(30, 41, 59, 0.72) !important;
            backdrop-filter: blur(8px);
            border-radius: 12px !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def load_all_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r") as f:
                data = json.load(f)
                data.setdefault("profiles", {})
                data.setdefault("shared_timetables", {})
                return data
        except Exception:
            pass
    return {
        "global_min_criteria": 75,
        "profiles": {},
        "shared_timetables": {},
    }


def save_all_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=4)


def section_key(college, section):
    return f"{college.strip().lower()}::{section.strip().lower()}"


def duration_end_date(start_iso, duration):
    try:
        start_d = datetime.strptime(start_iso, "%Y-%m-%d").date()
    except ValueError:
        start_d = date.today()

    if duration == "1 day":
        return start_d.isoformat()
    if duration == "1 week":
        return (start_d + timedelta(days=6)).isoformat()
    if duration == "1 month":
        return (start_d + timedelta(days=29)).isoformat()
    return None


def is_timetable_active_on(tt, check_date):
    if not tt or not tt.get("slots"):
        return False
    duration = tt.get("duration", "forever")
    if duration == "forever":
        return True
    try:
        start_d = datetime.strptime(tt.get("start_date"), "%Y-%m-%d").date()
        end_str = tt.get("end_date")
        end_d = datetime.strptime(end_str, "%Y-%m-%d").date() if end_str else date.max
        return start_d <= check_date <= end_d
    except Exception:
        return True


def sync_subjects_from_timetable(profile):
    tt = profile.get("routine_timetable", {})
    subjects = profile.setdefault("subjects", {})
    for slot in tt.get("slots", []):
        subj = slot.get("subject", "").strip()
        if subj and subj not in subjects:
            subjects[subj] = {"attended": 0, "total": 0}


def auto_mark_present_up_to_today(profile):
    today_obj = date.today()
    today_str = today_obj.isoformat()
    last_str = profile.get("last_synced_date")

    if not last_str:
        profile["last_synced_date"] = today_str
        return 0

    try:
        last_obj = datetime.strptime(last_str, "%Y-%m-%d").date()
    except ValueError:
        profile["last_synced_date"] = today_str
        return 0

    if last_obj >= today_obj:
        return 0

    tt = profile.get("routine_timetable", {})
    slots = tt.get("slots", [])
    subjects = profile.setdefault("subjects", {})
    auto_added = 0

    cursor = last_obj + timedelta(days=1)
    while cursor <= today_obj:
        if is_timetable_active_on(tt, cursor):
            day_label = DAYS_OF_WEEK[cursor.weekday()]
            for slot in slots:
                if slot.get("day") == day_label:
                    subj = slot.get("subject", "").strip()
                    if subj:
                        stats = subjects.setdefault(subj, {"attended": 0, "total": 0})
                        stats["attended"] = stats.get("attended", 0) + 1
                        stats["total"] = stats.get("total", 0) + 1
                        auto_added += 1
        cursor += timedelta(days=1)

    profile["last_synced_date"] = today_str
    return auto_added

def recount_classes_in_range(profile):
    """
    Counts all scheduled routine classes from routine_timetable['start_date']
    through today (or end_date if earlier than today) and updates subject totals.
    Preserves manual absent deductions by storing `manual_absences` per subject.
    """
    today_obj = date.today()
    tt = profile.get("routine_timetable", {})
    slots = tt.get("slots", [])
    subjects = profile.setdefault("subjects", {})
    absences = profile.setdefault("manual_absences", {})

    start_str = tt.get("start_date") or today_obj.isoformat()
    try:
        start_obj = datetime.strptime(start_str, "%Y-%m-%d").date()
    except ValueError:
        start_obj = today_obj

    end_str = tt.get("end_date")
    if end_str:
        try:
            end_obj = min(datetime.strptime(end_str, "%Y-%m-%d").date(), today_obj)
        except ValueError:
            end_obj = today_obj
    else:
        end_obj = today_obj

    scheduled_counts = {}
    cursor = start_obj
    while cursor <= end_obj:
        if is_timetable_active_on(tt, cursor):
            day_label = DAYS_OF_WEEK[cursor.weekday()]
            for slot in slots:
                if slot.get("day") == day_label:
                    subj = slot.get("subject", "").strip()
                    if subj:
                        scheduled_counts[subj] = scheduled_counts.get(subj, 0) + 1
        cursor += timedelta(days=1)

    for subj, total_held in scheduled_counts.items():
        missed = max(0, int(absences.get(subj, 0)))
        missed = min(missed, total_held)
        subjects[subj] = {
            "total": total_held,
            "attended": max(0, total_held - missed),
        }

    profile["last_synced_date"] = today_obj.isoformat()

def backfill_classes_from_start_date(profile):
    """Add-only backfill from routine_timetable['start_date'] up to today without deleting data."""
    today_obj = date.today()
    today_str = today_obj.isoformat()
    tt = profile.get("routine_timetable", {})
    slots = tt.get("slots", [])
    subjects = profile.setdefault("subjects", {})

    start_str = tt.get("start_date") or today_str
    try:
        start_obj = datetime.strptime(start_str, "%Y-%m-%d").date()
    except ValueError:
        start_obj = today_obj

    synced_dates = set(profile.setdefault("synced_schedule_dates", []))
    added = 0
    cursor = start_obj

    while cursor <= today_obj:
        c_str = cursor.isoformat()
        if c_str not in synced_dates and is_timetable_active_on(tt, cursor):
            day_label = DAYS_OF_WEEK[cursor.weekday()]
            for slot in slots:
                if slot.get("day") == day_label:
                    subj = slot.get("subject", "").strip()
                    if subj:
                        stats = subjects.setdefault(subj, {"attended": 0, "total": 0})
                        stats["attended"] = stats.get("attended", 0) + 1
                        stats["total"] = stats.get("total", 0) + 1
                        added += 1
            synced_dates.add(c_str)
        cursor += timedelta(days=1)

    profile["synced_schedule_dates"] = sorted(synced_dates)
    profile["last_synced_date"] = today_str
    return added

def scheduled_slots_for_date(profile, check_date):
    """Returns list of timetable slot dicts active for `check_date`."""
    tt = profile.get("routine_timetable", {})
    if not is_timetable_active_on(tt, check_date):
        return []
    day_label = DAYS_OF_WEEK[check_date.weekday()]
    return [
        slot for slot in tt.get("slots", [])
        if slot.get("day") == day_label and slot.get("subject", "").strip()
    ]


def is_subject_scheduled_today(profile, sub_name):
    """True if `sub_name` appears in today's active routine timetable."""
    today_slots = scheduled_slots_for_date(profile, date.today())
    target = sub_name.strip().lower()
    return any(s.get("subject", "").strip().lower() == target for s in today_slots)


def calculate_bunk_or_attend(attended, total, min_percentage):
    if total == 0:
        return "neutral", "No classes counted yet."

    current_pct = (attended / total) * 100
    target_ratio = min_percentage / 100.0

    if current_pct >= min_percentage:
        bunkable = math.floor((attended / target_ratio) - total)
        if bunkable > 0:
            return "safe", f"Safe! You can bunk **{bunkable}** more class(es) and stay above {min_percentage}%."
        return "warning", f"On the edge! You meet {min_percentage}%, so don't bunk the next class."

    if target_ratio >= 1.0:
        return "danger", "100% attendance required; missed classes cannot be recovered."

    needed = math.ceil((target_ratio * total - attended) / (1 - target_ratio))
    return "danger", f"Low attendance! Attend the next **{needed}** consecutive class(es) to reach {min_percentage}%."


st.set_page_config(
    page_title="Smart Engg Attendance & Timetable Hub",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

set_background("1m.webp")

all_data = load_all_data()
profiles = all_data.setdefault("profiles", {})
shared_timetables = all_data.setdefault("shared_timetables", {})

st.sidebar.title("🎓 Attendance Hub")
mode = st.sidebar.radio("Account", ["Select Existing Student", "Register New Student"])

active_key = None

if mode == "Register New Student":
    with st.sidebar.form("register_form", clear_on_submit=True):
        st.subheader("Registration Portal")
        reg_name = st.text_input("Name")
        reg_college = st.text_input("College Name")
        reg_section = st.text_input("Section (e.g., CSE-A)")
        reg_criteria = st.slider("Attendance Criteria (%)", 50, 95, 75, 5)
        reg_submit = st.form_submit_button("Register")

        if reg_submit:
            if not reg_name.strip() or not reg_college.strip() or not reg_section.strip():
                st.sidebar.error("Please fill Name, College Name, and Section.")
            else:
                s_key = section_key(reg_college, reg_section)
                existing_tt = shared_timetables.get(s_key)
                profile_id = f"{reg_name.strip()} ({reg_college.strip()} - {reg_section.strip()})"

                copied_tt = (
                    json.loads(json.dumps(existing_tt))
                    if existing_tt
                    else {
                        "duration": "forever",
                        "start_date": date.today().isoformat(),
                        "end_date": None,
                        "slots": [],
                    }
                )
                if existing_tt:
                    copied_tt["start_date"] = date.today().isoformat()
                    copied_tt["end_date"] = duration_end_date(
                        copied_tt["start_date"], copied_tt.get("duration", "forever")
                    )

                profiles[profile_id] = {
                    "name": reg_name.strip(),
                    "college": reg_college.strip(),
                    "section": reg_section.strip(),
                    "min_criteria": reg_criteria,
                    "last_synced_date": date.today().isoformat(),
                    "routine_timetable": copied_tt,
                    "exam_timetable": [],
                    "subjects": {},
                }
                sync_subjects_from_timetable(profiles[profile_id])
                save_all_data(all_data)
                st.session_state["current_profile"] = profile_id
                if existing_tt:
                    st.sidebar.success(
                        f"Registered! Matched {reg_college.strip()} / {reg_section.strip()} and loaded existing timetable."
                    )
                else:
                    st.sidebar.success(f"Registered {reg_name.strip()}! No existing timetable found yet for this section.")
                st.rerun()
else:
    profile_list = list(profiles.keys())
    if profile_list:
        default_idx = 0
        if st.session_state.get("current_profile") in profile_list:
            default_idx = profile_list.index(st.session_state["current_profile"])
        chosen = st.sidebar.selectbox("Choose Student", profile_list, index=default_idx)
        st.session_state["current_profile"] = chosen
        active_key = chosen

if not active_key or active_key not in profiles:
    st.title("🎓 Engineering Attendance & Timetable App")
    st.info("Use **Register New Student** in the left sidebar to enter your **Name**, **College Name**, and **Section**.")
    st.stop()

profile = profiles[active_key]
sync_subjects_from_timetable(profile)
added_count = auto_mark_present_up_to_today(profile)
backfilled_count = backfill_classes_from_start_date(profile)
if backfilled_count > 0:
    save_all_data(all_data)
    st.toast(f"Added {backfilled_count} class(es) from your routine start date!")

before_counts = {k: dict(v) for k, v in profile.get("subjects", {}).items()}
recount_classes_in_range(profile)
if profile.get("subjects", {}) != before_counts:
    save_all_data(all_data)


if added_count > 0:
    save_all_data(all_data)
    st.toast(f"Auto-marked {added_count} scheduled class(es) as Present up to today!")

min_criteria = profile.setdefault("min_criteria", 75)
subjects = profile.setdefault("subjects", {})
routine_tt = profile.setdefault(
    "routine_timetable",
    {"duration": "forever", "start_date": date.today().isoformat(), "end_date": None, "slots": []},
)
exam_tt = profile.setdefault("exam_timetable", [])

with st.sidebar:
    st.divider()
    st.caption(
        f"**Student:** {profile['name']}\n\n"
        f"**College:** {profile['college']}\n\n"
        f"**Section:** {profile['section']}"
    )
    new_crit = st.slider("Attendance Criteria (%)", 50, 95, min_criteria, 5)
    if new_crit != min_criteria:
        profile["min_criteria"] = new_crit
        save_all_data(all_data)
        st.rerun()

st.title(f"🎓 {profile['name']}'s Dashboard")
st.caption(
    f"{profile['college']} • Section **{profile['section']}** • Criteria: **{min_criteria}%** • "
    f"Last Auto-Sync: **{profile.get('last_synced_date')}**"
)

tab_att, tab_routine, tab_exam = st.tabs(
    ["📊 Attendance & Bunk Tracker", "🗓️ Routine Timetable", "📝 Exam Timetable"]
)


with tab_att:
    tomorrow_obj = date.today() + timedelta(days=1)
    tomorrow_day = DAYS_OF_WEEK[tomorrow_obj.weekday()]
    tomorrow_slots = []
    if is_timetable_active_on(routine_tt, tomorrow_obj):
        tomorrow_slots = [
            s for s in routine_tt.get("slots", [])
            if s.get("day") == tomorrow_day
        ]

    with st.container(border=True):
        st.markdown(f"#### 📅 Tomorrow's Schedule ({tomorrow_day}, {tomorrow_obj.isoformat()})")
        if tomorrow_slots:
            t_cols = st.columns(min(len(tomorrow_slots), 3))
            for idx, slot in enumerate(tomorrow_slots):
                col = t_cols[idx % len(t_cols)]
                subj_name = slot.get("subject", "Class").strip()
                time_slot = slot.get("time", "Scheduled").strip()
                col.info(f"**{subj_name}**\n\n🕒 `{time_slot}`")
        else:
            st.caption("🎉 No classes scheduled for tomorrow!")
    tot_att = sum(s.get("attended", 0) for s in subjects.values())
    tot_cls = sum(s.get("total", 0) for s in subjects.values())

    if tot_cls > 0:
        overall_pct = (tot_att / tot_cls) * 100
        m1, m2, m3 = st.columns(3)
        m1.metric("Overall Attendance", f"{overall_pct:.2f}%")
        m2.metric("Present Classes", tot_att)
        m3.metric("Total Classes", tot_cls)
        st.divider()

    with st.expander("➕ Add / Update a Subject Manually"):
        with st.form("manual_subject_form", clear_on_submit=True):
            m_sub = st.text_input("Subject Name (e.g., Phy, Chem, Math)")
            m_att = st.number_input("Attended Classes", min_value=0, value=0, step=1)
            m_tot = st.number_input("Total Classes Held", min_value=0, value=0, step=1)
            if st.form_submit_button("Save Subject"):
                clean_s = m_sub.strip()
                if not clean_s:
                    st.error("Enter a subject name.")
                elif m_att > m_tot:
                    st.error("Attended classes cannot exceed total classes.")
                else:
                    subjects[clean_s] = {"attended": m_att, "total": m_tot}
                    save_all_data(all_data)
                    st.rerun()

    if not subjects:
        st.info("No subjects yet. Add subjects in **Routine Timetable** or **Add / Update a Subject Manually** above.")
    else:
        for sub_name, stats in list(subjects.items()):
            att = stats.get("attended", 0)
            tot = stats.get("total", 0)
            pct = (att / tot * 100) if tot > 0 else 0.0

            with st.container(border=True):
                absences = profile.setdefault("manual_absences", {})
                att_choice = st.selectbox(
                    "Mark Class Status",
                    ["Present", "Absent"],
                    key=f"status_dd_{sub_name}", 
                )
                if st.button("Save Status", key=f"save_dd_{sub_name}"):
                    if att_choice == "Absent":
                        absences[sub_name] = absences.get(sub_name, 0) + 1
                        stats["total"] = max(stats.get("total", 0), 1)
                        stats["attended"] = max(0, stats.get("attended", 0) - 1)
                    else:
                        if absences.get(sub_name, 0) > 0:
                            absences[sub_name] -= 1
                            stats["attended"] = min(stats.get("total", 0), stats.get("attended", 0) + 1)
                        else:
                            stats["total"] = stats.get("total", 0) + 1
                            stats["attended"] = stats.get("attended", 0) + 1
                    save_all_data(all_data)
                    st.rerun()

                c_left, c_right = st.columns([3, 1])
                c_left.markdown(f"### {sub_name}")
                c_right.markdown(f"### {pct:.1f}%")
                st.write(f"Attended: **{att} / {tot}** classes")
                st.progress(min(pct / 100.0, 1.0))

                status, msg = calculate_bunk_or_attend(att, tot, min_criteria)
                if status == "safe":
                    st.success(msg)
                elif status == "warning":
                    st.warning(msg)
                elif status == "danger":
                    st.error(msg)
                else:
                    st.info(msg)

                b1, b2, b3 = st.columns([1.4, 1.3, 1])
                if b1.button("❌ Log 1 Absent", key=f"abs_{sub_name}"):
                    if tot == 0:
                        stats["total"] = 1
                    elif att > 0:
                        stats["attended"] = att - 1
                    save_all_data(all_data)
                    st.rerun()

                if b2.button("✅ Revert Absent", key=f"rev_{sub_name}"):
                    if att < tot:
                        stats["attended"] = att + 1
                        save_all_data(all_data)
                        st.rerun()

                if b3.button("🗑️ Delete", key=f"del_sub_{sub_name}"):
                    del subjects[sub_name]
                    save_all_data(all_data)
                    st.rerun()

                cur_start_str = routine_tt.get("start_date", "2026-10-08")
        

with tab_routine:
    st.subheader("Routine Timetable Setting")
    st.caption(
        "Set your **Day**, **Time**, and **Subject**, and choose how long this timetable applies: "
        "**1 day**, **1 week**, **1 month**, or **forever**."
    )

    cur_dur = routine_tt.get("duration", "forever")
    dur_idx = DURATIONS.index(cur_dur) if cur_dur in DURATIONS else 3
    cur_start_str = routine_tt.get("start_date", date.today().isoformat())
    try:
        cur_start_d = datetime.strptime(cur_start_str, "%Y-%m-%d").date()
    except ValueError:
        cur_start_d = date.today()

    
    chosen_start_d = st.date_input(
        "Routine Start Date",
        value=cur_start_d,
        key="routine_start_date_picker",
    )
    selected_dur = st.selectbox("Apply Timetable For", DURATIONS, index=dur_idx)

    if chosen_start_d.isoformat() != routine_tt.get("start_date") or selected_dur != routine_tt.get("duration", "forever"):
        routine_tt["duration"] = selected_dur
        routine_tt["start_date"] = chosen_start_d.isoformat()
        routine_tt["end_date"] = duration_end_date(routine_tt["start_date"], selected_dur)
        recount_classes_in_range(profile)
        s_key = section_key(profile["college"], profile["section"])
        shared_timetables[s_key] = json.loads(json.dumps(routine_tt))
        save_all_data(all_data)
        st.rerun()

    end_display = routine_tt.get("end_date") or "No end date (Forever)"
    st.write(
        f"Active Duration: **{routine_tt.get('duration', 'forever')}** | "
        f"Start: **{routine_tt.get('start_date')}** | End: **{end_display}**"
    )

    with st.form("add_slot_form", clear_on_submit=True):
        s_col1, s_col2, s_col3 = st.columns(3)
        slot_day = s_col1.selectbox("Day", DAYS_OF_WEEK)
        slot_time = s_col2.text_input("Time (e.g., 09:00 - 10:00)")
        slot_subj = s_col3.text_input("Subject (e.g., Phy, Chem, Math)")
        add_slot_btn = st.form_submit_button("Add to Routine Timetable")

        if add_slot_btn:
            if not slot_subj.strip():
                st.error("Please enter a subject name.")
            else:
                routine_tt.setdefault("slots", []).append(
                    {
                        "day": slot_day,
                        "time": slot_time.strip() or "Scheduled",
                        "subject": slot_subj.strip(),
                    }
                )
                sync_subjects_from_timetable(profile)
                s_key = section_key(profile["college"], profile["section"])
                shared_timetables[s_key] = json.loads(json.dumps(routine_tt))
                save_all_data(all_data)
                st.success("Timetable slot added and shared for your college & section.")
                st.rerun()

    slots = routine_tt.get("slots", [])
    if slots:
        st.markdown("#### Current Routine Schedule")
        for idx, sl in enumerate(list(slots)):
            r1, r2, r3, r4 = st.columns([1.2, 2, 2, 1])
            r1.write(f"**{sl.get('day')}**")
            r2.write(sl.get("time", ""))
            r3.write(f"**{sl.get('subject')}**")
            if r4.button("Remove", key=f"rm_slot_{idx}"):
                slots.pop(idx)
                s_key = section_key(profile["college"], profile["section"])
                shared_timetables[s_key] = json.loads(json.dumps(routine_tt))
                save_all_data(all_data)
                st.rerun()
    else:
        st.info("No routine slots added yet.")

with tab_exam:
    st.subheader("Exam Timetable & Remaining Exam Days")

    today_d = date.today()
    future_exam_dates = []
    for ex in exam_tt:
        try:
            ed = datetime.strptime(ex["date"], "%Y-%m-%d").date()
            if ed >= today_d:
                future_exam_dates.append(ed)
        except Exception:
            pass

    if future_exam_dates:
        exam_tt = profile.setdefault("exam_timetable", [])
        exams = exam_tt

        parsed_exam_dates = []
        for ex in exams:
            try:
                parsed_exam_dates.append(datetime.strptime(ex.get("date", ""), "%Y-%m-%d").date())
            except ValueError:
                pass

        max_exam_date = max(parsed_exam_dates).isoformat() if parsed_exam_dates else date.today().isoformat()
        rem_days = max(0, (max(parsed_exam_dates) - date.today()).days) if parsed_exam_dates else 0
        last_exam_d = max(future_exam_dates)
        remaining_days = (last_exam_d - today_d).days + 1

        upcoming_items = []
        for ex in exams:
            ex_date_str = ex.get("date", "")
            try:
                ex_d = datetime.strptime(ex_date_str, "%Y-%m-%d").date()
                if ex_d >= today_d:
                    days_left = (ex_d - today_d).days
                    subj_label = ex.get("subject", "Exam").strip() or "Exam"
                    time_label = ex.get("time", "").strip()
                    time_part = f", {time_label}" if time_label else ""
                    upcoming_items.append((ex_d, f"{subj_label} ({ex_date_str}{time_part}) — {days_left} day(s) left"))
            except ValueError:
                pass

        upcoming_items.sort(key=lambda item: item[0])

        if upcoming_items:
            breakdown_text = " • ".join(item[1] for item in upcoming_items)
            st.success(f"Upcoming exams countdown: {breakdown_text}")
        
    
    elif exam_tt:
        st.info("All listed exam dates have passed. Add new exam dates below if needed.")
    else:
        st.info("No exams added yet. Fill out your exam timetable below to see remaining exam days.")

    with st.form("add_exam_form", clear_on_submit=True):
        e1, e2, e3 = st.columns(3)
        ex_date = e1.date_input("Exam Date", value=today_d)
        ex_time = e2.text_input("Exam Time (e.g., 10:00 AM - 01:00 PM)")
        ex_sub = e3.text_input("Exam Subject")
        if st.form_submit_button("Add Exam"):
            if not ex_sub.strip():
                st.error("Please enter an exam subject.")
            else:
                exam_tt.append(
                    {
                        "date": ex_date.isoformat(),
                        "time": ex_time.strip() or "Exam Slot",
                        "subject": ex_sub.strip(),
                    }
                )
                exam_tt.sort(key=lambda x: x.get("date", ""))
                save_all_data(all_data)
                st.rerun()

    if exam_tt:
        st.markdown("#### Scheduled Exams")
        for idx, ex in enumerate(list(exam_tt)):
            c_a, c_b, c_c, c_d = st.columns([1.6, 2, 2, 1])
            c_a.write(f"**{ex.get('date')}**")
            c_b.write(ex.get("time", ""))
            c_c.write(f"**{ex.get('subject')}**")
            if c_d.button("Delete", key=f"del_ex_{idx}"):
                exam_tt.pop(idx)
                save_all_data(all_data)
                st.rerun()