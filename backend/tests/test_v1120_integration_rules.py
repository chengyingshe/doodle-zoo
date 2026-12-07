from app.domain.schedule_progress import mark_completed
from app.domain.legacy import daily_tasks
from datetime import date,timedelta


def test_daily_tasks_rotate_exactly_three_with_both_garden_tasks():
    seen=set()
    for i in range(30):
        day=str(date(2040,1,1)+timedelta(days=i))
        tasks=daily_tasks(day)
        assert len(tasks)==3 and len({t['id'] for t in tasks})==3
        assert tasks==daily_tasks(day)
        seen.update(t['id'] for t in tasks)
    assert seen=={'feed','rate','soothe','plant','harvest'}


def test_schedule_requires_twelve_completed_actual_slots():
    plan=[{'start':f'{i*2:02}:00','activity':'rest'} for i in range(12)]
    own={'intent':'rest','phase':'acting'};clock={'day':'2040-01-01'}
    for i,item in enumerate(plan):
        own['scheduleItem']=item
        assert mark_completed(own,clock,plan)==(i==11)
    assert not mark_completed(own,{'day':'2040-01-02'},plan)
    assert own['completedScheduleSlots']==['22:00']
    own['intent']='forage';own['scheduleItem']=plan[0]
    assert not mark_completed(own,{'day':'2040-01-02'},plan)
    assert own['completedScheduleSlots']==['22:00']
