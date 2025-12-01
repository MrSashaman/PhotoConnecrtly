from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from functools import wraps
import os
import sqlite3
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'steelfoxsecretkey12345'  # меняй на свой ключ
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 5 Мб лимит

if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

DB = 'steelfox.db'

# --- Работа с БД ---
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'User',
            blocked INTEGER DEFAULT 0
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            type TEXT NOT NULL,  -- photo/text
            text TEXT,
            photo_filename TEXT,
            location TEXT,
            shoot_time TEXT,
            created_at TEXT NOT NULL,
            visible INTEGER DEFAULT 1,
            likes INTEGER DEFAULT 0,
            dislikes INTEGER DEFAULT 0,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    ''')
    # Создаем admin mrSashaman если нет
    c.execute("SELECT id FROM users WHERE username = 'mrSashaman'")
    if c.fetchone() is None:
        c.execute("INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                  ('mrSashaman', generate_password_hash('123456'), 'Dev'))
    conn.commit()
    conn.close()

init_db()

# --- Декораторы ---
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        if is_blocked(session['user_id']):
            return render_template('blocked.html'), 403
        return f(*args, **kwargs)
    return decorated_function

def dev_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        user = get_user(session['user_id'])
        if not user or user['role'] != 'Dev':
            abort(403)
        if user['blocked']:
            return render_template('blocked.html'), 403
        return f(*args, **kwargs)
    return decorated_function

# --- Вспомогательные функции ---
def get_user(user_id):
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT * FROM users WHERE id=?', (user_id,))
    user = c.fetchone()
    conn.close()
    return user

def is_blocked(user_id):
    user = get_user(user_id)
    if user and user['blocked'] == 1:
        return True
    return False

def get_post(post_id):
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT * FROM posts WHERE id=?', (post_id,))
    post = c.fetchone()
    conn.close()
    return post

def update_post_visibility(conn, user_id, visible):
    c = conn.cursor()
    c.execute('UPDATE posts SET visible=? WHERE user_id=?', (visible, user_id))


# --- Роуты ---

@app.route('/')
def index():
    conn = get_db()
    c = conn.cursor()
    c.execute('''
        SELECT posts.*, users.username, users.blocked FROM posts
        JOIN users ON posts.user_id = users.id
        WHERE posts.visible = 1 AND users.blocked = 0
        ORDER BY posts.created_at DESC
    ''')
    posts = c.fetchall()
    conn.close()
    return render_template('index.html', posts=posts)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        if not username or not password:
            flash('Заполни все поля')
            return redirect(url_for('register'))

        conn = get_db()
        c = conn.cursor()
        try:
            c.execute('INSERT INTO users (username, password) VALUES (?, ?)',
                      (username, generate_password_hash(password)))
            conn.commit()
            flash('Регистрация прошла успешно, войди в аккаунт')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Такой ник уже занят')
            return redirect(url_for('register'))
        finally:
            conn.close()
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        conn = get_db()
        c = conn.cursor()
        c.execute('SELECT * FROM users WHERE username=?', (username,))
        user = c.fetchone()
        conn.close()
        if user and check_password_hash(user['password'], password):
            if user['blocked']:
                return render_template('blocked.html'), 403
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            flash('Вход выполнен')
            return redirect(url_for('index'))
        else:
            flash('Неверный логин или пароль')
            return redirect(url_for('login'))
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    session.clear()
    flash('Вышел из аккаунта')
    return redirect(url_for('index'))

@app.route('/profile/<int:user_id>')
def profile(user_id):
    user = get_user(user_id)
    if not user:
        abort(404)
    if user['blocked']:
        return render_template('blocked.html'), 403

    conn = get_db()
    c = conn.cursor()
    c.execute('''
        SELECT * FROM posts WHERE user_id=? AND visible=1 ORDER BY created_at DESC
    ''', (user_id,))
    posts = c.fetchall()
    conn.close()
    return render_template('profile.html', profile_user=user, posts=posts)

@app.route('/post/<int:post_id>')
def post_view(post_id):
    post = get_post(post_id)
    if not post:
        abort(404)
    user = get_user(post['user_id'])
    if not user or user['blocked'] or post['visible'] == 0:
        return render_template('blocked.html'), 403
    return render_template('post.html', post=post, user=user)


@app.route('/create_post', methods=['GET', 'POST'])
@login_required
def create_post():
    if request.method == 'POST':
        ptype = request.form.get('type')
        text = request.form.get('text', '').strip()
        location = request.form.get('location', '').strip()
        shoot_time = request.form.get('shoot_time', '').strip()
        photo_filename = None

        if ptype == 'photo':
            file = request.files.get('photo')
            if not file or file.filename == '':
                flash('Фото не выбрано')
                return redirect(url_for('create_post'))

            filename = secure_filename(file.filename)
            # сохраняем с уникальным именем
            filename = f"{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}_{filename}"
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            photo_filename = filename

        if ptype == 'text' and not text:
            flash('Текст пустой')
            return redirect(url_for('create_post'))

        conn = get_db()
        c = conn.cursor()
        c.execute('''
            INSERT INTO posts (user_id, type, text, photo_filename, location, shoot_time, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            session['user_id'],
            ptype,
            text if ptype == 'text' else None,
            photo_filename,
            location if location else None,
            shoot_time if shoot_time else None,
            datetime.utcnow().isoformat()
        ))
        conn.commit()
        conn.close()
        flash('Пост создан')
        return redirect(url_for('index'))
    return render_template('create_post.html')

@app.route('/like/<int:post_id>')
@login_required
def like(post_id):
    post = get_post(post_id)
    if not post or post['visible'] == 0:
        abort(404)
    conn = get_db()
    c = conn.cursor()
    c.execute('UPDATE posts SET likes = likes + 1 WHERE id=?', (post_id,))
    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for('index'))

@app.route('/dislike/<int:post_id>')
@login_required
def dislike(post_id):
    post = get_post(post_id)
    if not post or post['visible'] == 0:
        abort(404)
    conn = get_db()
    c = conn.cursor()
    c.execute('UPDATE posts SET dislikes = dislikes + 1 WHERE id=?', (post_id,))
    conn.commit()
    conn.close()
    return redirect(request.referrer or url_for('index'))

# --- Админка для Dev ---

@app.route('/admin')
@dev_required
def admin_panel():
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT * FROM users')
    users = c.fetchall()
    conn.close()
    return render_template('admin.html', users=users)

@app.route('/admin/set_dev/<int:user_id>')
@dev_required
def set_dev(user_id):
    if user_id == session['user_id']:
        flash('Нельзя менять свою роль')
        return redirect(url_for('admin_panel'))
    conn = get_db()
    c = conn.cursor()
    c.execute('UPDATE users SET role="Dev" WHERE id=?', (user_id,))
    conn.commit()
    conn.close()
    flash('Роль Dev выдана')
    return redirect(url_for('admin_panel'))

@app.route('/admin/block/<int:user_id>')
@dev_required
def block_user(user_id):
    if user_id == session['user_id']:
        flash('Нельзя заблокировать себя')
        return redirect(url_for('admin_panel'))
    conn = get_db()
    c = conn.cursor()
    c.execute('UPDATE users SET blocked=1 WHERE id=?', (user_id,))
    update_post_visibility(conn, user_id, 0)
    conn.commit()
    conn.close()
    flash('Пользователь заблокирован и посты скрыты')
    return redirect(url_for('admin_panel'))

@app.route('/admin/unblock/<int:user_id>')
@dev_required
def unblock_user(user_id):
    conn = get_db()
    c = conn.cursor()
    c.execute('UPDATE users SET blocked=0 WHERE id=?', (user_id,))
    update_post_visibility(conn, user_id, 1)
    conn.commit()
    conn.close()
    flash('Пользователь разблокирован')
    return redirect(url_for('admin_panel'))


# --- Ошибки ---
@app.errorhandler(403)
def forbidden(e):
    return render_template('blocked.html'), 403

@app.errorhandler(404)
def not_found(e):
    return '<h1>404 - Не найдено</h1>', 404

if __name__ == '__main__':
    app.run(debug=True)
