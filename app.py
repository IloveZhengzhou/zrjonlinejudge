import os
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from wtforms import StringField, TextAreaField, SubmitField, PasswordField, RadioField
from wtforms.validators import DataRequired, Length, EqualTo, ValidationError
import requests
import datetime
import mistune # 导入新库                                                               
from pygments import highlight # 导入高亮库
from pygments.lexers import get_lexer_by_name # 导入语言定义
from pygments.formatters import HtmlFormatter # 导入HTML格式化
from markupsafe import Markup # 导入Markup，防止HTML被转义
from dotenv import load_dotenv
from flask_login import LoginManager, UserMixin, login_user, logout_user, current_user, login_required
from flask_bcrypt import Bcrypt
from flask_wtf.file import FileField, FileAllowed, FileRequired
from werkzeug.utils import secure_filename
from PIL import Image # 用于验证图片

load_dotenv()

# 实现代码高亮
class HighlightRenderer(mistune.HTMLRenderer):
    def block_code(self, code, info=None):
        if not info:
            # 如果没有指定语言，返回普通的代码块
            return '<pre><code>' + mistune.escape(code) + '</code></pre>'
        
        try:
            lexer = get_lexer_by_name(info, stripall = True)
            formatter = HtmlFormatter()
            highlighted_code = highlight(code, lexer, formatter)
            return highlighted_code.replace('<div class="highlight">', f'<div class="highlight {mistune.escape(info)}">', 1)
        except:
            escaped_code = mistune.escape(code)
            escaped_info = mistune.escape(info)
            return f'<div class="highlight {escaped_info}"><pre><code>{escaped_code}</code></pre></div>'


# Flask 应用配置
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "a-very-secret-dav-key")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///blog.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = os.path.join(app.static_folder, "backgrounds")
app.config["ALLOWED_EXTENSIONS"] = {"png", "jpg", "jpeg", "gif"}
db = SQLAlchemy(app)
bcrypt = Bcrypt(app) # 初始化 Bcrypt

login_manager = LoginManager(app)
login_manager.login_view = "login" # 如果用户未登录尝试访问保护页面，重定向到登录页
login_manager.login_message = "请先登录以访问此页面。"
login_manager.login_message_category = "info"
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key = True)
    username = db.Column(db.String(20), unique = True, nullable = False)
    password_hash = db.Column(db.String(60), nullable = False)
    role = db.Column(db.String(20), nullable = False, default = "user") # 'user' or 'admin'
    posts = db.relationship("Post", backref = "author", lazy = True)

    def set_password(self, password):
        self.password_hash = bcrypt.generate_password_hash(password).decode('utf-8')

    def check_password(self, password):
        return bcrypt.check_password_hash(self.password_hash, password)


markdown = mistune.create_markdown(
    renderer=HighlightRenderer(),
    hard_wrap=True  
)

#数据库模型
class Post(db.Model):
    id = db.Column(db.Integer, primary_key = True)
    title = db.Column(db.String(120), nullable = False)
    content = db.Column(db.Text, nullable = False)
    date_posted = db.Column(db.DateTime, nullable = False, default = datetime.datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable = False)

    status = db.Column(db.String(20), nullable = False, default = "published")
    post_type = db.Column(db.String(20), nullable=False, default='article')

class Setting(db.Model):
    id = db.Column(db.Integer, primary_key = True)
    key = db.Column(db.String(50), unique = True, nullable = False)
    value = db.Column(db.String(200), nullable = True)

class SettingsForm(FlaskForm):
    background_image = FileField("选择新背景图片", validators = [
        FileAllowed(["jpg", "png", "jpeg", "gif"], "只允许上传图片！")
    ])
    submit = SubmitField("上传并更换")

#表单设计
class PostForm(FlaskForm):
    title = StringField("标题", validators = [DataRequired()])
    content = TextAreaField("内容", validators = [DataRequired()])
    submit = SubmitField("发布文章")

class RegistrationForm(FlaskForm):
    username = StringField("用户名", validators = [DataRequired(), Length(min = 2, max = 20)])
    password = PasswordField("密码", validators = [DataRequired(), Length(min = 6)])
    confirm_password = PasswordField("确认密码", validators = [DataRequired(), EqualTo("password")])
    submit = SubmitField("注册")

    def validate_username(self, username):
        user = User.query.filter_by(username=username.data).first()
        if user:
            raise ValidationError("该用户名已被使用，请选择其他用户名。")
        
class LoginForm(FlaskForm):
    username = StringField("用户名", validators = [DataRequired()])
    password = PasswordField("密码", validators = [DataRequired()])
    submit = SubmitField("登录")

JDOODLE_API_URL = "https://api.jdoodle.com/v1/execute"
JDOODLE_CLIENT_ID = os.environ.get("JDOODLE_CLIENT_ID")
JDOODLE_CLIENT_SECRET = os.environ.get("JDOODLE_CLIENT_SECRET")

JDOODLE_LANGUAGES = {
    "cpp" : {"lang" : "cpp17", "versionIndex" : "1"}, #c++17
    "python" : {"lang" : "python3", "versionIndex" : "4"},
}

#路由(网页URL)
@app.route('/')
def index():
    posts = Post.query.filter_by(status = "published").order_by(Post.date_posted.desc()).all()
    return render_template("index.html", posts = posts)

@app.route("/post/<int:post_id>")
def post(post_id):
    post = Post.query.get_or_404(post_id)
    if post.status != "published" and (not current_user.is_authenticated or current_user.role != "admin"):
        flash("This post is not available for viewing.", "danger")
        return redirect(url_for("index"))
    
    post.content_html = Markup(markdown(post.content))
    return render_template("post.html", post = post)

@app.route("/register", methods = ["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = RegistrationForm()
    if form.validate_on_submit():
        user = User(username = form.username.data, role = "user") 
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("您的账户已创建！现在可以登录了。", "success")
        return redirect(url_for("login"))
    return render_template("register.html", title = "Register", form = form)

@app.route("/login", methods = ["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            flash("登录成功！", "success") # 尝试跳转到用户之前想访问的页面，否则跳转到首页
            next_page = request.args.get("next")
            return redirect(next_page) if next_page else redirect(url_for("index"))
        else:
            flash("登录失败，请检查用户名和密码。", "danger")
    return render_template("login.html", title = "Login", form = form)

@app.route("/logout")
def logout():
    logout_user()
    return redirect(url_for("index"))

@app.route("/create", methods = ["GET", "POST"])
@login_required # 必须登录才能访问
def create_post():
    form = PostForm()
    if form.validate_on_submit():
        if current_user.role == "admin":
            status = "published"
            flash_message = "文章已成功发布！"
        else:
            status = "pending_approval"
            flash_message = "您的文章已提交审核！"
        
        new_post = Post(
            title = form.title.data, 
            content = form.content.data, 
            author = current_user, 
            status = status
        )
        
        db.session.add(new_post)
        db.session.commit()
        flash(flash_message, "success")
        return redirect(url_for("index"))
        
    return render_template("create_post.html", form = form)

@app.route("/post/<int:post_id>/delete", methods = ["POST"])
@login_required # 必须登录才能访问
def delete_post(post_id):
    post_to_delete = Post.query.get_or_404(post_id)
    
    if current_user.role == "admin":
        db.session.delete(post_to_delete)
        db.session.commit()
        flash("文章已删除。", "success")
    elif current_user.id == post_to_delete.user_id:
        post_to_delete.status = "pending_deletion"
        db.session.commit()
        flash("删除请求已提交审核。", "info")
    else:
        flash("您没有权限执行此操作。", "danger")
        
    return redirect(url_for("index"))

@app.route("/admin")
@login_required
def admin_dashboard():
    if current_user.role != "admin":
        flash("您没有权限访问此页面。", "danger")
        return redirect(url_for("index"))
    
    posts_for_creation_approval = Post.query.filter_by(status = "pending_approval").all()
    posts_for_deletion_approval = Post.query.filter_by(status = "pending_deletion").all()
    
    return render_template("admin.html",
                           creation_requests = posts_for_creation_approval,
                           deletion_requests = posts_for_deletion_approval)

@app.route("/admin/approve_creation/<int:post_id>", methods = ["POST"])
@login_required
def approve_creation(post_id):
    if current_user.role != "admin": return redirect(url_for("index"))
    post = Post.query.get_or_404(post_id)
    post.status = "published"
    db.session.commit()
    flash(f"文章 '{post.title}' 已被批准。", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/reject_creation/<int:post_id>", methods = ["POST"])
@login_required
def reject_creation(post_id):
    if current_user.role != "admin": return redirect(url_for("index"))
    post = Post.query.get_or_404(post_id)
    title = post.title
    db.session.delete(post)
    db.session.commit()
    flash(f"已拒绝并删除待审核文章 '{title}'。", "warning")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/approve_deletion/<int:post_id>", methods = ["POST"])
@login_required
def approve_deletion(post_id):
    if current_user.role != "admin": return redirect(url_for("index"))
    post = Post.query.get_or_404(post_id)
    title = post.title
    db.session.delete(post)
    db.session.commit()
    flash(f"删除请求已批准，文章 '{title}' 已被删除。", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/reject_deletion/<int:post_id>", methods = ["POST"])
@login_required
def reject_deletion(post_id):
    if current_user.role != "admin": return redirect(url_for("index"))
    post = Post.query.get_or_404(post_id)
    post.status = "published"
    db.session.commit()
    flash(f"已拒绝删除请求，文章 '{post.title}' 状态已恢复为已发布。", "info")
    return redirect(url_for("admin_dashboard"))

@app.route("/ide")
def ide():
    return render_template("ide.html", title = "在线编译")

@app.route("/api/run_code", methods = ["POST"])
def run_code():
    if not JDOODLE_CLIENT_ID or not JDOODLE_CLIENT_SECRET:
        return jsonify({"error": "JDoodle API credentials not configured on the server."}), 500

    data = request.get_json()
    language = data.get("language")
    code = data.get("code")
    stdin = data.get("stdin", "") # 获取标准输入，默认为空

    if not language or not code:
        return jsonify({"error": "Missing language or code."}), 400

    lang_details = JDOODLE_LANGUAGES.get(language)
    if not lang_details:
        return jsonify({"error": f"Unsupported language: {language}"}), 400

    payload = {
        "clientId": JDOODLE_CLIENT_ID,
        "clientSecret": JDOODLE_CLIENT_SECRET,
        "script": code,
        "stdin": stdin,
        "language": lang_details["lang"],
        "versionIndex": lang_details["versionIndex"]
    }

    try:
        proxies = {
            "http": None,
            "https": None,
        }
        response = requests.post(JDOODLE_API_URL, json = payload, proxies = proxies)
        response.raise_for_status()  # 如果请求失败，抛出异常
        result = response.json()
        
        # 提取性能数据
        cpu_time = result.get("cpuTime")
        memory = result.get("memory")

        # 将性能数据和输出一起返回
        return jsonify({
            "output": result.get("output", "No output from JDoodle."),
            "cpuTime": cpu_time,
            "memory": memory
        })

    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"Failed to connect to JDoodle API: {e}"}), 500
    except Exception as e:
        return jsonify({"error": f"An unexpected error occurred: {e}"}), 500

def is_image(filename):
    try:
        with Image.open(filename) as img:
            img.verify() # 验证文件头
        return True
    except:
        return False

@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if current_user.role != "admin":
        flash("您没有权限访问此页面。", "danger")
        return redirect(url_for("index"))

    form = SettingsForm()
    
    # 核心逻辑：只在表单提交并且文件确实存在时处理上传
    if form.validate_on_submit():
        file = form.background_image.data
        if file and file.filename:
            filename = secure_filename(file.filename)
            
            # 确保上传文件夹存在
            os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
            
            filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(filepath)

            # 验证文件是否真的是图片
            if not is_image(filepath):
                os.remove(filepath)  # 如果不是图片，删除它
                flash("上传的文件不是有效的图片格式。", "danger")
            else:
                # 更新数据库
                setting = Setting.query.filter_by(key="background_image").first()
                if not setting:
                    setting = Setting(key="background_image", value=filename)
                    db.session.add(setting)
                else:
                    # 删除旧的背景图片文件 (如果存在且不是同一个文件)
                    old_filepath = os.path.join(app.config["UPLOAD_FOLDER"], setting.value or "")
                    if setting.value and setting.value != filename and os.path.exists(old_filepath):
                        os.remove(old_filepath)
                    setting.value = filename
                
                db.session.commit()
                flash("背景图片已成功更换！", "success")
            
            # 无论上传成功与否，都重定向回 settings 页面
            return redirect(url_for("settings"))

    # 对于 GET 请求或上传时未选择文件的 POST 请求，都执行以下逻辑来渲染页面
    current_background_setting = Setting.query.filter_by(key="background_image").first()
    current_background = current_background_setting.value if current_background_setting else None
    
    return render_template("settings.html", title="网站设置", form=form, current_background=current_background)

@app.route("/remove_background")
@login_required
def remove_background():
    if current_user.role != "admin":
        return redirect(url_for("index"))
    
    setting = Setting.query.filter_by(key = "background_image").first()
    if setting and setting.value:
        # 删除文件
        filepath = os.path.join(app.config["UPLOAD_FOLDER"], setting.value)
        if os.path.exists(filepath):
            os.remove(filepath)
        
        # 更新数据库
        setting.value = None
        db.session.commit()
        flash("背景图片已移除。", "success")

    return redirect(url_for("settings"))

@app.context_processor
def inject_background():
    setting = Setting.query.filter_by(key = "background_image").first()
    background_image_url = None
    if setting and setting.value:
        background_image_url = url_for("static", filename = f"backgrounds/{setting.value}")
    return dict(background_image_url = background_image_url)

#主程序入口
if __name__ == "__main__":
    with app.app_context():
        db.create_all() # 第一次运行时创建数据库和表
    app.run(debug = True)