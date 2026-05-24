from __future__ import annotations

import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from email.message import EmailMessage
import smtplib

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
    send_file,
)
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "barberia.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "mr-barberia-dev-key")

ADMIN_EMAIL = "admin@mrbarberia.com"
ADMIN_PASSWORD = "admin123"
ADMIN_LOGIN = "admin123"
BARBER_LOGIN = "barbeiro123"
BARBER_EMAIL = "carlos@mrbarberia.com"


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_all(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    return get_db().execute(sql, args).fetchall()


def query_one(sql: str, args: tuple = ()) -> sqlite3.Row | None:
    return get_db().execute(sql, args).fetchone()


def execute(sql: str, args: tuple = ()) -> int:
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def send_email(to_email: str, subject: str, body: str) -> tuple[bool, str]:
    settings = query_one("SELECT * FROM email_settings ORDER BY id DESC LIMIT 1")
    smtp_host = os.environ.get("SMTP_HOST") or (settings["smtp_host"] if settings else "")
    smtp_port = int(os.environ.get("SMTP_PORT") or (settings["smtp_port"] if settings else 587))
    smtp_user = os.environ.get("SMTP_USER") or (settings["smtp_user"] if settings else "")
    smtp_password = os.environ.get("SMTP_PASSWORD") or (settings["smtp_password"] if settings else "")
    sender = os.environ.get("SMTP_FROM") or (settings["sender_email"] if settings else "contato@mrbarberia.com")

    if not smtp_host or not smtp_user or not smtp_password:
        print("\n--- EMAIL DE TESTE ---")
        print(f"Para: {to_email}")
        print(f"Assunto: {subject}")
        print(body)
        print("--- FIM DO EMAIL ---\n")
        return False, "SMTP não configurado. O email foi mostrado apenas no terminal."

    message = EmailMessage()
    message["From"] = sender
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(smtp_user, smtp_password)
            smtp.send_message(message)
    except Exception as error:
        return False, str(error)
    return True, "Email enviado com sucesso."


def init_db() -> None:
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.row_factory = sqlite3.Row
        schema = open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8").read()
        db.executescript(schema)
        db.commit()

    with app.app_context():
        seed_data()


def seed_data() -> None:
    db = get_db()
    existing = query_one("SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,))
    if not existing:
        execute(
            "INSERT INTO users (name, email, cpf, phone, password_hash, role, email_verified) VALUES (?, ?, ?, ?, ?, ?, 1)",
            ("Administrador", ADMIN_EMAIL, "00000000000", "83998076723", generate_password_hash(ADMIN_PASSWORD), "admin"),
        )
    if not query_one("SELECT id FROM services LIMIT 1"):
        services = [
            ("Corte social", "Acabamento limpo, tesoura e maquina.", 35),
            ("Corte degradê", "Degradê alinhado com finalização.", 45),
            ("Barba completa", "Toalha quente, navalha e hidratação.", 30),
            ("Corte + barba", "Combo completo MR. Barberia.", 70),
            ("Sobrancelha", "Design rápido e preciso.", 15),
        ]
        db.executemany("INSERT INTO services (name, description, price) VALUES (?, ?, ?)", services)
        db.commit()
    if not query_one("SELECT id FROM barbers LIMIT 1"):
        barber_user = execute(
            "INSERT INTO users (name, email, cpf, phone, password_hash, role, email_verified) VALUES (?, ?, ?, ?, ?, ?, 1)",
            ("Carlos Lima", "carlos@mrbarberia.com", "11111111111", "83998076723", generate_password_hash("barbeiro123"), "barber"),
        )
        barber_id = execute(
            """INSERT INTO barbers
               (user_id, name, cpf, rg, address, birth_date, age, email, phone, photo_url, commission_percent, completed_cuts)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
            (
                barber_user,
                "Carlos Lima",
                "11111111111",
                "1234567",
                "Rua Deputado Lemos Plinio Lemos, 81",
                "1995-04-10",
                31,
                "carlos@mrbarberia.com",
                "83998076723",
                "https://images.unsplash.com/photo-1621605815971-fbc98d665033?auto=format&fit=crop&w=900&q=80",
                45,
            ),
        )
        days = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado"]
        for day in days:
            execute(
                "INSERT INTO barber_schedules (barber_id, weekday, start_time, end_time) VALUES (?, ?, ?, ?)",
                (barber_id, day, "08:00", "18:00"),
            )


def current_user() -> sqlite3.Row | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    return query_one("SELECT * FROM users WHERE id = ?", (user_id,))


@app.context_processor
def inject_globals():
    return {
        "current_user": current_user(),
        "brand": "MR. Barberia",
        "tagline": "estilo - respeito - confiança",
    }


def require_role(*roles: str):
    def decorator(fn):
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                flash("Entre na sua conta para continuar.", "warning")
                return redirect(url_for("login", next=request.path))
            if user["role"] not in roles:
                flash("Acesso não autorizado.", "danger")
                return redirect(url_for("index"))
            return fn(*args, **kwargs)

        wrapper.__name__ = fn.__name__
        return wrapper

    return decorator


@app.route("/")
def index():
    return render_template(
        "index.html",
        services=query_all("SELECT * FROM services ORDER BY price"),
        barbers=query_all("SELECT * FROM barbers ORDER BY name"),
    )


@app.route("/servicos")
def services_page():
    return render_template("services.html", services=query_all("SELECT * FROM services ORDER BY price"))


@app.route("/barbeiros")
def barbers_page():
    barbers = query_all("SELECT * FROM barbers ORDER BY name")
    schedules = query_all("SELECT * FROM barber_schedules ORDER BY weekday, start_time")
    return render_template("barbers.html", barbers=barbers, schedules=schedules)


@app.route("/cadastro", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        if query_one("SELECT id FROM users WHERE email = ? OR cpf = ?", (email, request.form["cpf"])):
            flash("Email ou CPF já cadastrado.", "warning")
            return redirect(url_for("register"))
        token = secrets.token_urlsafe(32)
        execute(
            """INSERT INTO users (name, email, cpf, phone, password_hash, role, email_verified, verification_token)
               VALUES (?, ?, ?, ?, ?, 'client', 0, ?)""",
            (
                request.form["name"],
                email,
                request.form["cpf"],
                request.form["phone"],
                generate_password_hash(request.form["password"]),
                token,
            ),
        )
        link = url_for("verify_email", token=token, _external=True)
        ok, message = send_email(email, "Confirme seu cadastro na MR. Barberia", f"Confirme seu cadastro acessando: {link}")
        if ok:
            flash("Cadastro criado. Confirme o link enviado por email para liberar o acesso.", "success")
        else:
            flash(f"Cadastro criado, mas o email não foi enviado: {message}", "warning")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/verificar-email/<token>")
def verify_email(token: str):
    user = query_one("SELECT * FROM users WHERE verification_token = ?", (token,))
    if not user:
        flash("Link inválido ou já usado.", "danger")
        return redirect(url_for("login"))
    execute("UPDATE users SET email_verified = 1, verification_token = NULL WHERE id = ?", (user["id"],))
    flash("Email confirmado. Agora você pode acessar sua conta.", "success")
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        identifier = request.form["email"].strip().lower()
        login_aliases = {
            ADMIN_LOGIN: ADMIN_EMAIL,
            BARBER_LOGIN: BARBER_EMAIL,
        }
        lookup_email = login_aliases.get(identifier, identifier)
        user = query_one("SELECT * FROM users WHERE email = ?", (lookup_email,))
        if not user or not check_password_hash(user["password_hash"], request.form["password"]):
            flash("Email ou senha inválidos.", "danger")
            return redirect(url_for("login"))
        if not user["email_verified"]:
            flash("Confirme seu email antes de entrar.", "warning")
            return redirect(url_for("login"))
        session["user_id"] = user["id"]
        if user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        if user["role"] == "barber":
            return redirect(url_for("barber_dashboard"))
        return redirect(request.args.get("next") or url_for("booking"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Você saiu da conta.", "success")
    return redirect(url_for("index"))


@app.route("/agendamentos", methods=["GET", "POST"])
@require_role("client")
def booking():
    user = current_user()
    if request.method == "POST":
        service_ids = request.form.getlist("service_ids")
        if not service_ids:
            flash("Escolha pelo menos um serviço.", "warning")
            return redirect(url_for("booking"))
        appointment_id = execute(
            """INSERT INTO appointments (client_id, barber_id, appointment_date, appointment_time, status)
               VALUES (?, ?, ?, ?, 'pendente')""",
            (user["id"], request.form["barber_id"], request.form["appointment_date"], request.form["appointment_time"]),
        )
        for service_id in service_ids:
            execute("INSERT INTO appointment_services (appointment_id, service_id) VALUES (?, ?)", (appointment_id, service_id))
        barber = query_one("SELECT * FROM barbers WHERE id = ?", (request.form["barber_id"],))
        ok, message = send_email(
            user["email"],
            "Agendamento confirmado - MR. Barberia",
            f"Seu horário com {barber['name']} ficou marcado para {request.form['appointment_date']} às {request.form['appointment_time']}.",
        )
        if ok:
            flash("Agendamento confirmado. Enviamos os detalhes por email.", "success")
        else:
            flash(f"Agendamento confirmado, mas o email não foi enviado: {message}", "warning")
        return redirect(url_for("my_appointments"))
    schedules = [dict(row) for row in query_all("SELECT * FROM barber_schedules ORDER BY weekday")]
    return render_template(
        "booking.html",
        barbers=query_all("SELECT * FROM barbers ORDER BY name"),
        schedules=schedules,
        services=query_all("SELECT * FROM services ORDER BY name"),
    )


@app.route("/meus-agendamentos")
@require_role("client")
def my_appointments():
    rows = query_all(
        """SELECT a.*, b.name AS barber_name, GROUP_CONCAT(s.name, ', ') AS services
           FROM appointments a
           JOIN barbers b ON b.id = a.barber_id
           LEFT JOIN appointment_services aps ON aps.appointment_id = a.id
           LEFT JOIN services s ON s.id = aps.service_id
           WHERE a.client_id = ?
           GROUP BY a.id
           ORDER BY a.appointment_date DESC, a.appointment_time DESC""",
        (current_user()["id"],),
    )
    return render_template("my_appointments.html", appointments=rows)


@app.route("/admin")
@require_role("admin")
def admin_dashboard():
    today = datetime.now().date().isoformat()
    stats = query_one(
        """SELECT COUNT(*) AS cuts, COALESCE(SUM(s.price), 0) AS revenue
           FROM appointments a
           JOIN appointment_services aps ON aps.appointment_id = a.id
           JOIN services s ON s.id = aps.service_id
           WHERE a.appointment_date = ? AND a.status = 'concluido'""",
        (today,),
    )
    commissions = query_one(
        """SELECT COALESCE(SUM(s.price * b.commission_percent / 100.0), 0) AS total
           FROM appointments a
           JOIN barbers b ON b.id = a.barber_id
           JOIN appointment_services aps ON aps.appointment_id = a.id
           JOIN services s ON s.id = aps.service_id
           WHERE a.appointment_date = ? AND a.status = 'concluido'""",
        (today,),
    )
    history = query_all(
        """SELECT a.appointment_date AS day, COUNT(DISTINCT a.id) AS cuts, COALESCE(SUM(s.price), 0) AS revenue
           FROM appointments a
           JOIN appointment_services aps ON aps.appointment_id = a.id
           JOIN services s ON s.id = aps.service_id
           WHERE a.status = 'concluido' AND a.appointment_date >= date('now', '-30 day')
           GROUP BY a.appointment_date
           ORDER BY a.appointment_date""",
    )
    return render_template("admin/dashboard.html", stats=stats, commissions=commissions, history=history)


@app.route("/admin/servicos", methods=["GET", "POST"])
@require_role("admin")
def admin_services():
    if request.method == "POST":
        if request.form.get("id"):
            execute(
                "UPDATE services SET name = ?, description = ?, price = ? WHERE id = ?",
                (request.form["name"], request.form["description"], request.form["price"], request.form["id"]),
            )
        else:
            execute(
                "INSERT INTO services (name, description, price) VALUES (?, ?, ?)",
                (request.form["name"], request.form["description"], request.form["price"]),
            )
        flash("Serviço salvo.", "success")
        return redirect(url_for("admin_services"))
    return render_template("admin/services.html", services=query_all("SELECT * FROM services ORDER BY name"))


@app.route("/admin/servicos/<int:service_id>/excluir", methods=["POST"])
@require_role("admin")
def delete_service(service_id: int):
    execute("DELETE FROM services WHERE id = ?", (service_id,))
    flash("Serviço excluído.", "success")
    return redirect(url_for("admin_services"))


@app.route("/admin/barbeiros")
@require_role("admin")
def admin_barbers():
    return render_template("admin/barbers.html", barbers=query_all("SELECT * FROM barbers ORDER BY name"))


@app.route("/admin/barbeiros/<int:barber_id>")
@require_role("admin")
def admin_barber_detail(barber_id: int):
    barber = query_one("SELECT * FROM barbers WHERE id = ?", (barber_id,))
    agenda = query_all(
        """SELECT a.*, u.name AS client_name, GROUP_CONCAT(s.name, ', ') AS services
           FROM appointments a
           JOIN users u ON u.id = a.client_id
           LEFT JOIN appointment_services aps ON aps.appointment_id = a.id
           LEFT JOIN services s ON s.id = aps.service_id
           WHERE a.barber_id = ? AND a.appointment_date = date('now')
           GROUP BY a.id
           ORDER BY a.appointment_time""",
        (barber_id,),
    )
    schedules = query_all("SELECT * FROM barber_schedules WHERE barber_id = ?", (barber_id,))
    return render_template("admin/barber_detail.html", barber=barber, agenda=agenda, schedules=schedules)


@app.route("/admin/criar-conta", methods=["GET", "POST"])
@require_role("admin")
def create_barber():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        if query_one("SELECT id FROM users WHERE email = ? OR cpf = ?", (email, request.form["cpf"])):
            flash("Já existe uma conta com esse email ou CPF.", "warning")
            return redirect(url_for("create_barber"))
        user_id = execute(
            "INSERT INTO users (name, email, cpf, phone, password_hash, role, email_verified) VALUES (?, ?, ?, ?, ?, 'barber', 1)",
            (request.form["name"], email, request.form["cpf"], request.form["phone"], generate_password_hash(request.form["password"])),
        )
        barber_id = execute(
            """INSERT INTO barbers (user_id, name, cpf, rg, address, birth_date, age, email, phone, photo_url, commission_percent)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                request.form["name"],
                request.form["cpf"],
                request.form["rg"],
                request.form["address"],
                request.form["birth_date"],
                request.form["age"],
                email,
                request.form["phone"],
                request.form["photo_url"],
                request.form["commission_percent"],
            ),
        )
        for day in request.form.getlist("weekdays"):
            execute(
                "INSERT INTO barber_schedules (barber_id, weekday, start_time, end_time) VALUES (?, ?, ?, ?)",
                (barber_id, day, request.form["start_time"], request.form["end_time"]),
            )
        flash("Conta de barbeiro criada.", "success")
        return redirect(url_for("admin_barbers"))
    return render_template("admin/create_barber.html", weekdays=["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"])


@app.route("/admin/barbeiros/<int:barber_id>/excluir", methods=["POST"])
@require_role("admin")
def delete_barber(barber_id: int):
    barber = query_one("SELECT * FROM barbers WHERE id = ?", (barber_id,))
    if not barber:
        flash("Barbeiro não encontrado.", "warning")
        return redirect(url_for("admin_barbers"))
    appointment_ids = [row["id"] for row in query_all("SELECT id FROM appointments WHERE barber_id = ?", (barber_id,))]
    for appointment_id in appointment_ids:
        execute("DELETE FROM appointment_services WHERE appointment_id = ?", (appointment_id,))
    execute("DELETE FROM appointments WHERE barber_id = ?", (barber_id,))
    execute("DELETE FROM barber_schedules WHERE barber_id = ?", (barber_id,))
    execute("DELETE FROM barbers WHERE id = ?", (barber_id,))
    execute("DELETE FROM users WHERE id = ?", (barber["user_id"],))
    flash("Barbeiro excluído.", "success")
    return redirect(url_for("admin_barbers"))


@app.route("/admin/clientes")
@require_role("admin")
def admin_clients():
    clients = query_all(
        """SELECT u.*,
                  SUM(CASE WHEN a.status = 'concluido' THEN 1 ELSE 0 END) AS completed,
                  SUM(CASE WHEN a.status = 'pendente' THEN 1 ELSE 0 END) AS pending
           FROM users u
           LEFT JOIN appointments a ON a.client_id = u.id
           WHERE u.role = 'client'
           GROUP BY u.id
           ORDER BY u.name"""
    )
    return render_template("admin/clients.html", clients=clients)


@app.route("/admin/agendamentos")
@require_role("admin")
def admin_appointments():
    rows = query_all(
        """SELECT a.*, u.name AS client_name, b.name AS barber_name, GROUP_CONCAT(s.name, ', ') AS services
           FROM appointments a
           JOIN users u ON u.id = a.client_id
           JOIN barbers b ON b.id = a.barber_id
           LEFT JOIN appointment_services aps ON aps.appointment_id = a.id
           LEFT JOIN services s ON s.id = aps.service_id
           GROUP BY a.id
           ORDER BY a.appointment_date DESC, a.appointment_time DESC"""
    )
    return render_template("admin/appointments.html", appointments=rows)


@app.route("/admin/email", methods=["GET", "POST"])
@require_role("admin")
def admin_email():
    if request.method == "POST":
        if request.form.get("action") == "test":
            ok, message = send_email(
                request.form["test_email"],
                "Teste de email - MR. Barberia",
                "Se você recebeu esta mensagem, o SMTP da MR. Barberia está funcionando.",
            )
            flash(message, "success" if ok else "danger")
            return redirect(url_for("admin_email"))
        execute("DELETE FROM email_settings")
        execute(
            "INSERT INTO email_settings (sender_email, smtp_host, smtp_port, smtp_user, smtp_password) VALUES (?, ?, ?, ?, ?)",
            (
                request.form["sender_email"],
                request.form["smtp_host"],
                request.form["smtp_port"],
                request.form["smtp_user"],
                request.form["smtp_password"],
            ),
        )
        flash("Configuração de email salva.", "success")
        return redirect(url_for("admin_email"))
    return render_template("admin/email.html", settings=query_one("SELECT * FROM email_settings ORDER BY id DESC LIMIT 1"))


@app.route("/admin/relatorio.pdf")
@require_role("admin")
def admin_report():
    path = os.path.join(BASE_DIR, "relatorio_mr_barberia.pdf")
    rows = query_all(
        """SELECT a.appointment_date, a.appointment_time, u.name AS client_name, b.name AS barber_name, a.status
           FROM appointments a
           JOIN users u ON u.id = a.client_id
           JOIN barbers b ON b.id = a.barber_id
           WHERE a.appointment_date >= date('now', '-30 day')
           ORDER BY a.appointment_date DESC"""
    )
    text = "MR. Barberia - Relatorio dos ultimos 30 dias\n\n" + "\n".join(
        f"{r['appointment_date']} {r['appointment_time']} - {r['client_name']} com {r['barber_name']} - {r['status']}" for r in rows
    )
    pdf_bytes = build_simple_pdf(text)
    with open(path, "wb") as f:
        f.write(pdf_bytes)
    return send_file(path, as_attachment=True, download_name="relatorio_mr_barberia.pdf")


@app.route("/barbeiro")
@require_role("barber")
def barber_dashboard():
    barber = query_one("SELECT * FROM barbers WHERE user_id = ?", (current_user()["id"],))
    today = datetime.now().date().isoformat()
    rows = query_all(
        """SELECT a.*, u.name AS client_name, GROUP_CONCAT(s.name, ', ') AS services, COALESCE(SUM(s.price), 0) AS total
           FROM appointments a
           JOIN users u ON u.id = a.client_id
           LEFT JOIN appointment_services aps ON aps.appointment_id = a.id
           LEFT JOIN services s ON s.id = aps.service_id
           WHERE a.barber_id = ? AND a.appointment_date = ?
           GROUP BY a.id
           ORDER BY a.appointment_time""",
        (barber["id"], today),
    )
    completed = [r for r in rows if r["status"] == "concluido"]
    total = sum(float(r["total"] or 0) for r in completed)
    return render_template("barber/dashboard.html", barber=barber, appointments=rows, total=total)


@app.route("/barbeiro/agendamento/<int:appointment_id>/status", methods=["POST"])
@require_role("barber")
def update_appointment_status(appointment_id: int):
    status = request.form["status"]
    payment = request.form.get("payment_method")
    execute("UPDATE appointments SET status = ?, payment_method = ? WHERE id = ?", (status, payment, appointment_id))
    if status == "concluido":
        barber = query_one("SELECT b.* FROM barbers b JOIN appointments a ON a.barber_id = b.id WHERE a.id = ?", (appointment_id,))
        execute("UPDATE barbers SET completed_cuts = completed_cuts + 1 WHERE id = ?", (barber["id"],))
    flash("Agendamento atualizado.", "success")
    return redirect(url_for("barber_dashboard"))


@app.route("/enviar-lembretes")
def send_reminders():
    now = datetime.now()
    soon = now + timedelta(hours=2)
    rows = query_all(
        """SELECT a.*, u.email, u.name AS client_name, b.name AS barber_name
           FROM appointments a
           JOIN users u ON u.id = a.client_id
           JOIN barbers b ON b.id = a.barber_id
           WHERE a.status = 'pendente' AND a.reminder_sent = 0 AND a.appointment_date = ?""",
        (now.date().isoformat(),),
    )
    sent = 0
    for row in rows:
        appointment_dt = datetime.fromisoformat(f"{row['appointment_date']} {row['appointment_time']}")
        if now <= appointment_dt <= soon:
            send_email(row["email"], "Lembrete do seu corte", f"{row['client_name']}, seu corte com {row['barber_name']} será às {row['appointment_time']}.")
            execute("UPDATE appointments SET reminder_sent = 1 WHERE id = ?", (row["id"],))
            sent += 1
    return {"sent": sent}


def build_simple_pdf(text: str) -> bytes:
    lines = text.splitlines()[:45]
    stream_lines = ["BT", "/F1 12 Tf", "50 780 Td"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_lines.append(f"({safe}) Tj")
        stream_lines.append("0 -18 Td")
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode("latin-1", errors="ignore")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj",
        b"5 0 obj << /Length " + str(len(stream)).encode() + b" >> stream\n" + stream + b"\nendstream endobj",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj + b"\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(pdf)


if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        init_db()
    app.run(debug=True)
