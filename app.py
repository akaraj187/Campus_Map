from flask import Flask, jsonify
from flask_cors import CORS
import json

app = Flask(__name__)
CORS(app)

# Load the downloaded OpenStreetMap data with UTF-8 encoding
with open('campus_data.json', 'r', encoding='utf-8') as file:
    campus_geojson = json.load(file)

@app.route('/api/map', methods=['GET'])
def get_map():
    return jsonify(campus_geojson)

if __name__ == '__main__':
    app.run(debug=True, port=5000)