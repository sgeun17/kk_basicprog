import datetime


def validate_makeup_group(
    cancellation, group, previous_group=None, *,
    enrolled_student_ids,
    validate_makeup_students,
    find_class_by_id,
    read_cancellations,
    get_class_sessions_on,
):
    order_error = (
        "E_MAKEUP_ORDER", "보강 차수는 진행 순서대로 입력해야 합니다.", "group"
    )

    if not group:
        return "E_FILE_FORMAT", "보강 차수가 하나 이상 필요합니다.", "group"

    target_period = group[0]["휴강교시"]
    cancelled_periods = cancellation["휴강교시"].split()
    class_id = cancellation["반ID"]
    target_students = set(enrolled_student_ids(class_id))

    if len(group) > len(target_students):
        return "E_FILE_FORMAT", "보강 차수 개수가 올바르지 않습니다.", "group"

    # 1. 한 휴강 교시의 차수가 1, 2, ... 순서로 들어왔는지 확인한다.
    for expected_turn, makeup in enumerate(group, start=1):
        if (
            target_period not in cancelled_periods
            or makeup["휴강ID"] != cancellation["휴강ID"]
            or makeup["휴강교시"] != target_period
        ):
            return "E_FILE_FORMAT", "보강이 해당 휴강 교시를 가리켜야 합니다.", "group"

        if makeup["차수"] != str(expected_turn):
            return order_error

    # 2. 각 학생이 이번 교시 보강에 정확히 한 번 배정됐는지 확인한다.
    assigned = set()
    duplicates = set()

    for makeup in group:
        students = makeup["참여학생목록"].split()
        issue = validate_makeup_students(class_id, students)
        if issue:
            code, message, _ = issue
            return code, message, "group"

        for student in students:
            if student in assigned:
                duplicates.add(student)
            assigned.add(student)

    if duplicates:
        ids = " ".join(sorted(duplicates))
        return (
            "E_FILE_FORMAT",
            f"같은 교시의 보강에 두 번 배정된 학생이 있습니다: {ids}",
            "group",
        )

    missing = target_students - assigned
    if missing:
        ids = " ".join(sorted(missing))
        return (
            "E_FILE_FORMAT",
            f"보강에 배정되지 않은 수강생이 있습니다: {ids}",
            "group",
        )

    # 3. 날짜와 교시를 비교해 보강이 진행 순서대로 배치됐는지 확인한다.
    slots = [
        (makeup["보강날짜"], int(makeup["보강교시"]))
        for makeup in group
    ]

    for earlier, later in zip(slots, slots[1:]):
        if later <= earlier:
            return order_error

    if previous_group:
        previous_last = previous_group[-1]
        previous_slot = (
            previous_last["보강날짜"],
            int(previous_last["보강교시"]),
        )
        if slots[0] <= previous_slot:
            return (
                "E_MAKEUP_ORDER",
                "앞 교시의 보강이 끝난 뒤에 시작해야 합니다.",
                "previous_group",
            )

    # 4. 분할 보강의 첫 차수와 마지막 차수 사이에 정규 수업이 있는지 확인한다.
    if len(slots) == 1:
        return None

    first_slot, last_slot = slots[0], slots[-1]
    class_record = find_class_by_id(class_id)
    cancellations = read_cancellations() + [cancellation]

    current_day = datetime.date.fromisoformat(
        max(first_slot[0], class_record["시작날짜"])
    )
    last_day = datetime.date.fromisoformat(
        min(last_slot[0], class_record["종료날짜"])
    )

    while current_day <= last_day:
        day_text = current_day.isoformat()
        periods = get_class_sessions_on(class_record, day_text, cancellations)

        for period in sorted(periods):
            if first_slot < (day_text, period) < last_slot:
                return (
                    "E_MAKEUP_ORDER",
                    f"보강 차수 사이에 정규 수업이 있습니다: {day_text} {period}교시",
                    "group",
                )

        if current_day == last_day:
            break
        current_day += datetime.timedelta(days=1)

    return None


def input_split_makeups(
    cancellation, period, students, pending, previous, remaining, *,
    data, ui, can_issue, input_slot, retry,
):
    print("===== 보강 쪼개기 입력 =====")
    print(f"반 ID: {cancellation['반ID']}")
    print(f"휴강 날짜: {cancellation['휴강날짜']}")
    print(f"휴강 교시: {period}교시")

    print("보강 대상 수강생")
    names = {student["학생ID"]: student["이름"] for student in data.read_students()}
    for student_id in students:
        print(f"{student_id} {names[student_id]}")

    if len(students) == 1:
        print("수강생이 1명이면 분할 보강을 할 수 없습니다.")
        return []

    while True:
        value = ui.ask_required("보강 차수 개수를 입력하세요")
        if (
            value.isascii()
            and value.isdecimal()
            and not value.startswith("0")
            and len(value) <= len(str(len(students)))
            and 2 <= int(value) <= len(students)
        ):
            count = int(value)
            break
        print(f"[E_FILE_FORMAT] 차수 개수는 2 이상 {len(students)} 이하여야 합니다.")

    if not can_issue(data.ID_MAKEUP, len(pending) + count + remaining, data.MAKEUPS):
        return None

    while True:
        group = []
        for turn in range(1, count + 1):
            record = {
                "보강ID": None,
                "휴강ID": None,
                "휴강교시": str(period),
                "차수": str(turn),
            }
            print(f"[{turn}차 보강]")
            if not input_slot(
                cancellation, record, pending + group,
                previous if turn == 1 else None, True,
            ):
                return []
            group.append(record)

        issue = data.validate_makeup_group(cancellation, group, previous)
        if issue is None:
            return group
        if retry(issue) != "group":
            return []
