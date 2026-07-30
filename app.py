import os
from datetime import datetime, date, timedelta

from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash)
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'admin123')
app.secret_key = os.environ.get('SECRET_KEY') or ADMIN_PASSWORD or 'consensus-circle-secret'

# ---- 数据库 ----
# 部署到 Render 时，平台会自动注入 DATABASE_URL（PostgreSQL）。
# 本地未配置时回退到 SQLite，方便先在本机测试。
raw_url = os.environ.get('DATABASE_URL')
if raw_url:
    # Render 提供的是 postgres:// 前缀，SQLAlchemy 2.x 需要 postgresql://
    if raw_url.startswith('postgres://'):
        raw_url = raw_url.replace('postgres://', 'postgresql://', 1)
    app.config['SQLALCHEMY_DATABASE_URI'] = raw_url
else:
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'schedules.db')
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + db_path
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_pre_ping': True}

db = SQLAlchemy(app)

# 日程分类与对应主题色
CATEGORIES = {
    '工作': '#2563eb',
    '学习': '#7c3aed',
    '生活': '#10b981',
    '会议': '#f59e0b',
    '其他': '#6b7280',
}


class Schedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    time = db.Column(db.String(10), nullable=True)     # "HH:MM"
    category = db.Column(db.String(50), nullable=True)
    note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def as_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'date': self.date.isoformat(),
            'time': self.time,
            'category': self.category,
            'note': self.note,
        }


def date_label(d, today):
    week = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
    w = week[d.weekday()]
    base = f'{d.month}月{d.day}日 {w}'
    if d == today:
        return f'今天 · {base}'
    if d == today + timedelta(days=1):
        return f'明天 · {base}'
    if d == today - timedelta(days=1):
        return f'昨天 · {base}'
    return base


@app.route('/')
def index():
    schedules = (Schedule.query
                 .order_by(Schedule.date.asc(),
                           Schedule.time.is_(None).asc(),
                           Schedule.time.asc())
                 .all())
    today = date.today()
    groups = []
    current = None
    for s in schedules:
        if current is None or current['key'] != s.date.isoformat():
            current = {'key': s.date.isoformat(),
                       'label': date_label(s.date, today),
                       'events': []}
            groups.append(current)
        current['events'].append(s)

    stats = {
        'total': len(schedules),
        'upcoming': sum(1 for s in schedules if s.date >= today),
        'past': sum(1 for s in schedules if s.date < today),
    }
    return render_template('index.html',
                           groups=groups,
                           stats=stats,
                           today=today,
                           is_admin=session.get('admin', False),
                           categories=CATEGORIES)


@app.route('/login', methods=['POST'])
def login():
    pwd = request.form.get('password', '')
    if pwd == ADMIN_PASSWORD:
        session['admin'] = True
        flash('登录成功，现在可以管理日程。', 'success')
    else:
        flash('密码错误。', 'error')
    return redirect(url_for('index'))


@app.route('/logout')
def logout():
    session.pop('admin', None)
    flash('已退出管理。', 'success')
    return redirect(url_for('index'))


def _parse_form():
    title = request.form.get('title', '').strip()
    date_str = request.form.get('date', '').strip()
    time_str = request.form.get('time', '').strip() or None
    category = request.form.get('category', '其他') or '其他'
    note = request.form.get('note', '').strip() or None
    return title, date_str, time_str, category, note


@app.route('/add', methods=['POST'])
def add():
    if not session.get('admin'):
        flash('请先登录后再操作。', 'error')
        return redirect(url_for('index'))
    title, date_str, time_str, category, note = _parse_form()
    if not title or not date_str:
        flash('标题和日期不能为空。', 'error')
        return redirect(url_for('index'))
    try:
        d = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        flash('日期格式无效。', 'error')
        return redirect(url_for('index'))
    db.session.add(Schedule(title=title, date=d, time=time_str,
                            category=category, note=note))
    db.session.commit()
    flash('日程已添加。', 'success')
    return redirect(url_for('index'))


@app.route('/edit/<int:sid>', methods=['POST'])
def edit(sid):
    if not session.get('admin'):
        flash('请先登录后再操作。', 'error')
        return redirect(url_for('index'))
    s = Schedule.query.get_or_404(sid)
    title, date_str, time_str, category, note = _parse_form()
    if not title or not date_str:
        flash('标题和日期不能为空。', 'error')
        return redirect(url_for('index'))
    try:
        d = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        flash('日期格式无效。', 'error')
        return redirect(url_for('index'))
    s.title = title
    s.date = d
    s.time = time_str
    s.category = category
    s.note = note
    db.session.commit()
    flash('日程已更新。', 'success')
    return redirect(url_for('index'))


@app.route('/delete/<int:sid>', methods=['POST'])
def delete(sid):
    if not session.get('admin'):
        flash('请先登录后再操作。', 'error')
        return redirect(url_for('index'))
    s = Schedule.query.get_or_404(sid)
    db.session.delete(s)
    db.session.commit()
    flash('日程已删除。', 'success')
    return redirect(url_for('index'))


@app.route('/api/schedules')
def api_schedules():
    items = [s.as_dict() for s in
             Schedule.query
             .order_by(Schedule.date.asc(),
                       Schedule.time.is_(None).asc(),
                       Schedule.time.asc()).all()]
    return items


with app.app_context():
    db.create_all()


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
