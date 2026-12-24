"""Example exams for the demo. The first answer is the right one here; `add` spreads the right answers out."""

EXAMS = {
    "Web developer": [
        ("Python", "What does a Python list comprehension return?", "A new list", "A generator", "A tuple", "A view on the old list"),
        ("Python", "Which type cannot be a dictionary key?", "A list", "A string", "A tuple of numbers", "An integer"),
        ("Python", "What happens when a function changes a list it was given as an argument?", "The caller sees the change", "Python raises an error", "Only a copy is changed", "The change is lost on return"),
        ("Django", "What does select_related do?", "Joins related rows into the same query", "Runs a query for each row", "Caches the page", "Locks the rows until the transaction ends"),
        ("Django", "Why does a form that changes data need a CSRF token?", "So another website cannot send it in the user's name", "So the password is encrypted", "So the form loads faster", "So the browser remembers the values"),
        ("Django", "What is a migration?", "A recorded change to the database structure", "A copy of the database", "A move to another server", "A cached query"),
        ("React", "What is the key of a list item for?", "To recognise the same item between renders", "To sort the list", "To encrypt the item", "To set the tab order"),
        ("React", "When does an effect with an empty list of dependencies run?", "After the first render", "Before every render", "Never", "Only when the page closes"),
        ("PostgreSQL", "What is an index good for?", "Finding rows without reading the whole table", "Making every insert faster", "Saving disk space", "Removing duplicate rows"),
        ("PostgreSQL", "What does a rolled-back transaction leave behind?", "None of its changes", "The changes made before the error", "Only the inserts", "Only the updates"),
        ("Web", "Which status code says that the record was not found?", "404", "200", "301", "500"),
        ("Web", "How should a password be stored?", "As a slow, salted hash", "Encrypted with a shared key", "As plain text in a private table", "In a cookie")],
    "Site engineer": [
        ("Concrete", "What does the slump test measure?", "How workable fresh concrete is", "The strength after 28 days", "The air content", "The temperature"),
        ("Concrete", "Why is fresh concrete kept wet?", "So the cement can harden fully", "To clean the surface", "To make it lighter", "To slow the workers down"),
        ("Concrete", "What does more water than designed do to concrete?", "It makes it weaker", "It makes it stronger", "It changes only the colour", "Nothing"),
        ("Concrete", "What does M25 say about concrete?", "25 N/mm² strength after 28 days", "25 kg of cement per bag", "25 mm stones", "25 minutes of mixing"),
        ("Steel", "Why does reinforcement need cover?", "It protects the steel from rust and fire", "It makes the bars longer", "It saves cement", "It makes the slab lighter"),
        ("Steel", "Where does a simply supported beam need its main steel?", "At the bottom, in the middle of the span", "At the top, in the middle", "Only at the supports", "Only at the sides"),
        ("Survey", "What does a level give you?", "Differences in height", "The bearing of a line", "The weight of soil", "The area of a plot"),
        ("Survey", "What is a bench mark?", "A point of known height", "The first column", "The site office", "A mark on the boundary wall"),
        ("Safety", "From which depth does an excavation in loose soil need support or slopes?", "As soon as somebody works in it and the sides could fall, checked before each shift", "Only below ten metres", "Only in the rain", "Never"),
        ("Safety", "Who may take down part of a scaffold?", "A trained scaffolder", "Whoever needs the pipes", "The youngest worker", "Anyone after work"),
        ("Planning", "What is the critical path?", "The chain of tasks that sets the earliest finish", "The most expensive tasks", "The most dangerous tasks", "The tasks of one contractor")],
    "Accounts executive": [
        ("Bookkeeping", "What does a bank reconciliation compare?", "Our bank ledger with the bank's statement", "Sales with purchases", "This year with last year", "Salaries with attendance"),
        ("Bookkeeping", "On which side is an increase in expenses recorded?", "Debit", "Credit", "Both", "Neither"),
        ("Bookkeeping", "What is depreciation?", "Spreading the cost of an asset over its life", "The market price of an asset", "A loan repayment", "A tax refund"),
        ("Bookkeeping", "What does a trial balance prove?", "That debits equal credits", "That there was no fraud", "That the profit is right", "That the tax is paid"),
        ("GST", "What is input tax credit?", "Tax paid on purchases set off against tax on sales", "A loan from the bank", "A discount for early payment", "Income tax paid in advance"),
        ("GST", "Which tax applies to a sale to another state?", "IGST", "CGST and SGST", "Only SGST", "None"),
        ("Excel", "What does $A$1 keep fixed when a formula is copied?", "The column and the row", "Only the column", "Only the row", "The colour"),
        ("Control", "Why should one person not both make and approve a payment?", "So a mistake or fraud is noticed", "So it takes longer", "Because the bank forbids it", "To use more paper")],
}


def add(title, user, shift=1):
    from talent.models import Exam, ExamQuestion

    rows = EXAMS[title]
    e = Exam.objects.create(title=f"{title}: theory", minutes=20, asked=min(8, len(rows)), pass_percent=60, status="approved", approved_by=user, created_by=user)
    for i, (topic, text, *options) in enumerate(rows):
        at, right = (i * 3 + shift) % len(options), options.pop(0)
        options.insert(at, right)
        ExamQuestion.objects.create(exam=e, topic=topic, text=text, options=options, answer=at + 1, created_by=user)
    return e


def sat(app, exam, right, days, flags=()):
    """A finished exam, as if the candidate had taken it some days ago."""
    import datetime

    from django.utils import timezone

    from talent.models import ExamSitting

    then = timezone.now() - datetime.timedelta(days=days)
    rows = list(exam.questions.order_by("id")[:exam.asked])
    questions = [{"text": q.text, "topic": q.topic, "options": q.options, "right": q.answer - 1} for q in rows]
    answers = {str(i): q["right"] if i < right else (q["right"] + 1) % len(q["options"]) for i, q in enumerate(questions)}
    score = right * 100 // len(rows)
    return ExamSitting.objects.create(application=app, exam=exam, status="finished", open_until=then + datetime.timedelta(days=2), started_at=then - datetime.timedelta(minutes=16), ends_at=then + datetime.timedelta(minutes=4), finished_at=then, questions=questions, answers=answers, score=score, passed=score >= exam.pass_percent,
                                      flags=[{"kind": k, "at": (then - datetime.timedelta(minutes=m)).isoformat(), "last": (then - datetime.timedelta(minutes=m)).isoformat(), "times": n, "picture": None} for k, m, n in flags], review="to_review" if flags else "none")
