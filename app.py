from flask import Flask, session, render_template_string, request, redirect
import pandas as pd
import random
import re
from datetime import datetime
import os

from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)
app.secret_key = "cefr_test_secret_key_123"

# =========================
# Database config
# =========================
# Local default: SQLite file (cefr.db)
# Production: set DATABASE_URL (e.g., Postgres). Render often uses postgres:// -> fix to postgresql://
db_url = os.environ.get("DATABASE_URL", "sqlite:///cefr.db")
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# =========================
# DB Models
# =========================
class Student(db.Model):
    __tablename__ = "students"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    email = db.Column(db.String(200), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

class TestResult(db.Model):
    __tablename__ = "test_results"
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False, index=True)
    final_level = db.Column(db.String(20), nullable=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    finished_at = db.Column(db.DateTime, nullable=True)

    student = db.relationship("Student", backref=db.backref("tests", lazy=True))

class TestRound(db.Model):
    __tablename__ = "test_rounds"
    id = db.Column(db.Integer, primary_key=True)
    test_result_id = db.Column(db.Integer, db.ForeignKey("test_results.id"), nullable=False, index=True)
    level = db.Column(db.String(20), nullable=False)
    correct = db.Column(db.Integer, nullable=False)
    total = db.Column(db.Integer, nullable=False)
    all_correct = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    test_result = db.relationship("TestResult", backref=db.backref("rounds", lazy=True))

# Create tables if not exist (simple approach)
with app.app_context():
    db.create_all()

# =========================
# Question helpers
# =========================
def load_questions(level):
    try:
        file_path = f"questions/{level}.xlsx"
        df = pd.read_excel(file_path)
        return df.to_dict("records")
    except Exception as e:
        print(f"Error loading {level} questions: {e}")
        return []

def get_random_questions(level, count=3):
    questions = load_questions(level)
    return random.sample(questions, min(count, len(questions)))

def parse_options(options_string):
    options = []
    if pd.isna(options_string) or not options_string:
        return options

    options_text = str(options_string).strip()
    matches = re.findall(r"\(([a-c])\)\s*([^\(]+)", options_text)

    for letter, text in matches:
        options.append((letter.upper(), text.strip()))
    return options

def check_stopping_conditions(test_history, current_level):
    # stop if 10 rounds
    if len(test_history) >= 10:
        return current_level

    # if reached A2 and last round not all correct -> stop at A2
    if current_level == "A2" and len(test_history) > 0 and (not test_history[-1]["all_correct"]):
        return "A2"

    return None

# =========================
# Routes
# =========================
@app.route("/")
def home():
    return """
    <h1>CEFR Grammar Test</h1>
    <p><a href="/register">Start New Test</a></p>
    <p><a href="/admin">Admin Panel</a></p>
    """

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()

        if not (name and email):
            return "Please fill in both name and email fields."

        # Find existing student by email, else create
        student = Student.query.filter_by(email=email).first()
        if not student:
            student = Student(name=name, email=email)
            db.session.add(student)
            db.session.commit()
        else:
            # Update name if user typed a new one (optional)
            if student.name != name:
                student.name = name
                db.session.commit()

        # Create a new test session record
        test = TestResult(student_id=student.id, started_at=datetime.utcnow())
        db.session.add(test)
        db.session.commit()

        # Store in session
        session["student_id"] = student.id
        session["student_name"] = student.name
        session["student_email"] = student.email
        session["test_result_id"] = test.id

        return redirect("/start-test")

    html = """
    <h1>Student Registration</h1>
    <form method="post">
        <p><label>Name:</label><br>
        <input type="text" name="name" required style="padding:8px;width:300px;"></p>
        <p><label>Email:</label><br>
        <input type="email" name="email" required style="padding:8px;width:300px;"></p>
        <button type="submit" style="padding:10px 20px;">Start Test</button>
    </form>
    """
    return render_template_string(html)

@app.route("/start-test")
def start_test():
    if not session.get("student_id") or not session.get("test_result_id"):
        return redirect("/register")

    session["current_level"] = "B1_plus"
    session["test_started"] = True
    session["test_history"] = []
    session["current_questions"] = get_random_questions("B1_plus", 3)
    return redirect("/show-questions")

@app.route("/show-questions")
def show_questions():
    if not session.get("test_started"):
        return redirect("/start-test")

    current_level = session["current_level"]
    questions = session["current_questions"]

    html = f"""
    <h1>Level: {current_level}</h1>
    <p>Student: {session.get('student_name')} ({session.get('student_email')})</p>
    <form action="/submit-answers" method="post">
    """

    for i, q in enumerate(questions, 1):
        options = parse_options(q.get("options", ""))
        html += f"""
        <div style="border:1px solid #ccc; padding:15px; margin:10px;">
            <h3>Question {i}: {q.get('question', '')}</h3>
        """
        for opt_val, opt_text in options:
            html += f'<input type="radio" name="q{i}" value="{opt_val}" required> {opt_val}) {opt_text}<br>'

        # NOTE: This keeps your original approach (hidden correct answers).
        # In production, you'd want to validate server-side by question_id.
        html += f'<input type="hidden" name="correct_q{i}" value="{q.get("answer", "")}"></div>'

    html += """<button type="submit">Submit Answers</button></form>"""
    return render_template_string(html)

@app.route("/submit-answers", methods=["POST"])
def submit_answers():
    if not session.get("test_started"):
        return redirect("/start-test")

    current_level = session["current_level"]
    questions = session["current_questions"]

    correct_count = 0
    total_questions = len(questions)

    for i in range(1, total_questions + 1):
        user_answer = request.form.get(f"q{i}")
        correct_answer = request.form.get(f"correct_q{i}", "")

        match = re.search(r"\(([a-c])\)", str(correct_answer))
        correct_letter = match.group(1).upper() if match else ""

        if user_answer == correct_letter:
            correct_count += 1

    all_correct = (correct_count == total_questions)

    level_order = ["A2", "B1", "B1_plus", "B2", "C1"]
    current_index = level_order.index(current_level)
    new_level = current_level

    # ======== SPECIAL RULE ==========
    if current_level == "C1":
        final_result = "C1"
        session["test_started"] = False
    else:
        if current_level == "B2" and all_correct:
            new_level = "C1"
            final_result = None
        else:
            if all_correct and current_index < len(level_order) - 1:
                new_level = level_order[current_index + 1]
            elif (not all_correct) and current_index > 0:
                new_level = level_order[current_index - 1]
            else:
                new_level = current_level

            final_result = check_stopping_conditions(session.get("test_history", []), new_level)
    # ================================

    # Save this round in session history
    session["test_history"].append({
        "level": current_level,
        "correct": correct_count,
        "total": total_questions,
        "all_correct": all_correct
    })

    # Save round to DB immediately
    test_result_id = session.get("test_result_id")
    if test_result_id:
        round_row = TestRound(
            test_result_id=test_result_id,
            level=current_level,
            correct=correct_count,
            total=total_questions,
            all_correct=all_correct,
            created_at=datetime.utcnow()
        )
        db.session.add(round_row)
        db.session.commit()

    # Update session level
    session["current_level"] = new_level

    # If FINAL → update DB + STOP
    if final_result:
        session["test_started"] = False

        # Update TestResult row
        test = TestResult.query.get(test_result_id) if test_result_id else None
        if test:
            test.final_level = final_result
            test.finished_at = datetime.utcnow()
            db.session.commit()

        html = f"""
        <h1>Test Completed 🎉</h1>
        <h2>Your CEFR Level: {final_result}</h2>
        <p>Student: {session.get('student_name')} ({session.get('student_email')})</p>
        <h3>Test History</h3>
        <ul>
        """
        for entry in session["test_history"]:
            html += f"<li>{entry['level']}: {entry['correct']}/{entry['total']}</li>"
        html += "</ul><a href='/register'>Start New Test</a> | <a href='/'>Home</a>"
        return render_template_string(html)

    # Continue with next round
    session["current_questions"] = get_random_questions(new_level, 3)

    html = f"""
    <h1>Results</h1>
    <p>You got {correct_count} out of {total_questions} correct.</p>
    <p>Next Level: {new_level}</p>
    <a href="/show-questions">Continue →</a>
    """
    return render_template_string(html)

@app.route("/admin")
def admin_dashboard():
    # Show latest results first
    results = TestResult.query.order_by(TestResult.started_at.desc()).limit(200).all()

    html = """
    <h1>Admin Panel</h1>
    <h2>All Results (DB)</h2>
    <table border="1" style="width:100%;border-collapse:collapse;">
    <tr>
        <th>Name</th><th>Email</th><th>Final Level</th>
        <th>Total Rounds</th><th>History</th><th>Started</th><th>Finished</th>
    </tr>
    """

    for r in results:
        student = r.student
        rounds = r.rounds or []
        html += "<tr>"
        html += f"<td>{student.name if student else ''}</td>"
        html += f"<td>{student.email if student else ''}</td>"
        html += f"<td><b>{r.final_level if r.final_level else '(in progress)'}</b></td>"
        html += f"<td>{len(rounds)}</td>"
        html += "<td>"
        for rd in rounds:
            html += f"{rd.level}: {rd.correct}/{rd.total}<br>"
        html += "</td>"
        html += f"<td>{r.started_at.strftime('%Y-%m-%d %H:%M:%S') if r.started_at else ''}</td>"
        html += f"<td>{r.finished_at.strftime('%Y-%m-%d %H:%M:%S') if r.finished_at else ''}</td>"
        html += "</tr>"

    html += "</table><br><a href='/'>Home</a>"
    return render_template_string(html)

# =========================
# Entry point (deploy-ready)
# =========================
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    app.run(host="0.0.0.0", port=port)
