# YOLOv3 Human Detection

detect.py is a Python script for performing human detection using the YOLOv3 (You Only Look Once) object detection algorithm. It utilizes a pre-trained YOLOv3 model to detect humans in images or videos.

## Requirements

- Python 3.x
- OpenCV (cv2)
- NumPy
- pySerial

## Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/jishnu1202/iot-home.git
   ```
2. Install the required dependencies:
   
    ```bash
    pip install -r requirements.txt
    ```

3. Create `local_settings.json` next to `detect.py` and fill in your own values. Git ignores this file.

   ```json
   {
     "telegram_bot_token": "YOUR_BOT_TOKEN",
     "telegram_chat_id": "YOUR_CHAT_ID",
     "api_url": "YOUR_UPDATE_URL_WITH_API_KEY"
   }
   ```

4. Run the project:

   ```bash
   python detect.py
   ```
