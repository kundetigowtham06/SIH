from flask import Flask, jsonify
from ultralytics import YOLO
from pymongo import MongoClient
import requests, os, uuid
from datetime import datetime
from bson import ObjectId

# Flask app
app = Flask(__name__)
UPLOAD_FOLDER = "/tmp/uploads"  # ephemeral storage on Render
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# YOLO model setup
MODEL_FILE = "best.pt"
MODEL_URL = "https://your-public-link.com/best.pt"  # replace with your hosted model if needed

# Download model if not exists
if not os.path.exists(MODEL_FILE):
    print("Downloading YOLO weights...")
    r = requests.get(MODEL_URL, stream=True)
    with open(MODEL_FILE, "wb") as f:
        for chunk in r.iter_content(1024):
            f.write(chunk)

model = YOLO(MODEL_FILE)

# MongoDB Atlas connection
MONGO_URI = "mongodb+srv://SIH:sih2025@sih.ouvirm3.mongodb.net/Civic_Connect?retryWrites=true&w=majority"
client = MongoClient(MONGO_URI)
db = client["Civic_Connect"]
complaints = db["complaints"]
potholes = db["potholes"]

@app.route("/process_all", methods=["GET"])
def process_all_complaints():
    try:
        all_complaints = list(complaints.find({}))
        if not all_complaints:
            return jsonify({"message": "No complaints found"}), 404

        inserted = []
        for complaint in all_complaints:
            image_url = complaint.get("imageUrl")
            if not image_url:
                continue

            # Download image temporarily
            filename = str(uuid.uuid4()) + ".jpg"
            filepath = os.path.join(UPLOAD_FOLDER, filename)
            try:
                resp = requests.get(image_url, stream=True, timeout=10)
                resp.raise_for_status()
                with open(filepath, "wb") as f:
                    for chunk in resp.iter_content(1024):
                        f.write(chunk)
            except:
                continue  # skip if image fails

            # Run YOLO detection
            results = model(filepath)
            pothole_count = sum(len(r.boxes) for r in results)

            # Update complaint status
            new_status = "Accepted" if pothole_count > 0 else "Not Accepted"
            complaints.update_one(
                {"_id": complaint["_id"]},
                {"$set": {"status": new_status, "updatedAt": datetime.utcnow()}}
            )

            # Insert into potholes collection (same as complaint + potholeCount)
            pothole_doc = complaint.copy()
            pothole_doc["_id"] = ObjectId()  # new ID for potholes collection
            pothole_doc["potholeCount"] = pothole_count
            pothole_doc["detectedAt"] = datetime.utcnow()
            potholes.insert_one(pothole_doc)

            inserted.append({
                "complaintId": str(complaint["_id"]),
                "status": new_status,
                "potholeCount": pothole_count
            })

            # Cleanup temporary image
            if os.path.exists(filepath):
                os.remove(filepath)

        return jsonify({
            "message": "All complaints processed, potholes inserted and statuses updated",
            "inserted": inserted
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    # Use Render's PORT environment variable
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
