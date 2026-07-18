import os
import threading
import json
from uuid import uuid4
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from werkzeug.utils import secure_filename
from models import db, Session, Result, FrameData


upload_bp = Blueprint("upload", __name__)

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ********************************************************************
# Background processing function
# Runs process_video and saves results to database
# ********************************************************************
def run_processing(app, video_path, session_id):
    with app.app_context():
        try:
            # Import heavy processing modules lazily to avoid import-time failures
            from processing.video import process_video
            # helper to write progress to instance file
            def write_progress(pct: int):
                try:
                    path = os.path.join('instance', f'progress_{session_id}.json')
                    with open(path, 'w') as fh:
                        json.dump({'progress': int(pct)}, fh)
                except Exception as _:
                    pass

            write_progress(0)

            # Run video processing with progress callback
            results = process_video(
                video_path=video_path,
                output_path="output.mp4",
                progress_callback=write_progress
            )

            # Save frame data to database
            for row in results["frame_data"]:
                frame_entry = FrameData(
                    session_id=session_id,
                    frame=row["frame"],
                    student=row["student"],
                    yaw=row["yaw"],
                    pitch=row["pitch"],
                    attention=row["attention"]
                )
                db.session.add(frame_entry)

            # Save summary results to database
            for student, data in results["summary"].items():
                total = data["Total"]
                if total == 0:
                    continue
                result_entry = Result(
                    session_id=session_id,
                    student=f"Student {student}",
                    attentive_percent=round((data["Attentive"] / total) * 100, 2),
                    partial_percent=round((data["Partial"] / total) * 100, 2),
                    inattentive_percent=round((data["Inattentive"] / total) * 100, 2)
                )
                db.session.add(result_entry)

            # Convert video to H264
            os.system("ffmpeg -i output.mp4 -vcodec libx264 output_fixed.mp4 -y && mv output_fixed.mp4 output.mp4")

            # Update session status to done
            session = Session.query.get(session_id)
            session.status = "done"
            db.session.commit()
            # mark progress complete
            try:
                path = os.path.join('instance', f'progress_{session_id}.json')
                with open(path, 'w') as fh:
                    json.dump({'progress': 100}, fh)
            except Exception:
                pass

        except Exception as e:
            print(f"Processing error: {e}")
            session = Session.query.get(session_id)
            session.status = "error"
            db.session.commit()


# ********************************************************************
# Upload video (protected)
# Requires: Bearer token in header
# ********************************************************************
@upload_bp.route("/upload", methods=["POST"])
@jwt_required()
def upload_video():
    from flask import current_app

    teacher_id = get_jwt_identity()

    if "video" not in request.files:
        return jsonify({"error": "No video file sent"}), 400

    file = request.files["video"]

    if file.filename == "":
        return jsonify({"error": "No file selected"}), 400

    # Save the uploaded file using its real extension so OpenCV can read it reliably.
    original_name = secure_filename(file.filename)
    _, extension = os.path.splitext(original_name)
    if not extension:
        extension = ".mp4"

    video_name = f"input_{uuid4().hex}{extension.lower()}"
    video_path = os.path.join(UPLOAD_FOLDER, video_name)

    try:
        file.save(video_path)
    except Exception as exc:
        return jsonify({"error": f"Failed to save uploaded file: {exc}"}), 500

    # Create a new session in database
    new_session = Session(
        teacher_id=teacher_id,
        video_name=file.filename,
        status="processing"
    )
    db.session.add(new_session)
    db.session.commit()

    # Start processing in background thread
    thread = threading.Thread(
        target=run_processing,
        args=(current_app._get_current_object(), video_path, new_session.id)
    )
    thread.start()

    return jsonify({
        "message": "Video uploaded! Processing started.",
        "session_id": new_session.id
    }), 200


# ********************************************************************
# Progress endpoint (protected)
# Returns progress percent (0-100) and session status
# ********************************************************************
@upload_bp.route("/progress/<int:session_id>", methods=["GET"])
@jwt_required()
def get_progress(session_id):
    session = Session.query.get(session_id)
    if not session:
        return jsonify({"error": "Session not found"}), 404

    path = os.path.join('instance', f'progress_{session_id}.json')
    progress = 0
    if os.path.exists(path):
        try:
            with open(path, 'r') as fh:
                data = json.load(fh)
                progress = int(data.get('progress', 0))
        except Exception:
            progress = 0
    else:
        # If no file but status is done, return 100
        if session.status == 'done':
            progress = 100

    return jsonify({"progress": progress, "status": session.status}), 200


# ********************************************************************
# Check processing status (protected)
# ********************************************************************
@upload_bp.route("/status/<int:session_id>", methods=["GET"])
@jwt_required()
def get_status(session_id):
    session = Session.query.get(session_id)

    if not session:
        return jsonify({"error": "Session not found"}), 404

    return jsonify({"status": session.status}), 200