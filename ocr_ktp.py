from PIL import Image
import pytesseract
import re
from flask import Flask, request, jsonify
import os
import uuid # Untuk membuat nama file sementara yang unik

# --- KONFIGURASI PENTING ---
# Pastikan Anda mengarahkan ini ke lokasi tesseract.exe yang benar di sistem Anda
# Atau pastikan Tesseract sudah terinstal dan ada di PATH
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

app = Flask(__name__)

def extract_text_from_image(image_path):
    """
    Mengekstrak teks dari gambar menggunakan Tesseract OCR.
    """
    try:
        img = Image.open(image_path)
        # Konfigurasi Tesseract:
        # --psm 6: Assume a single uniform block of text. (Baik untuk KTP)
        # --oem 3: Gunakan mesin OCR Tesseract yang paling baru (LSTM).
        config = '--psm 6 --oem 3' 
        # Menggunakan bahasa Indonesia ('ind')
        text = pytesseract.image_to_string(img, lang='ind', config=config) 
        return text
    except FileNotFoundError:
        print(f"Error: File gambar tidak ditemukan di '{image_path}'")
        return None
    except pytesseract.TesseractNotFoundError:
        print("Error: Tesseract is not installed or not in your PATH.")
        print("Please ensure Tesseract-OCR is installed and tesseract_cmd is correctly set.")
        return None
    except Exception as e:
        print(f"Terjadi kesalahan saat melakukan OCR: {e}")
        return None

def clean_value(value):
    """
    Fungsi pembantu untuk membersihkan nilai string dari karakter yang tidak diinginkan
    dan normalisasi spasi.
    """
    if value is None:
        return None
    
    # Hapus karakter noise OCR umum yang tidak relevan dengan data KTP
    cleaned = re.sub(r'[\'"`~_|\\]', '', value) # Menghapus karakter: ', `, ", ~, _, |, \
    # Hapus juga karakter non-word yang bukan spasi, titik, koma, garis miring, tanda hubung, atau titik dua
    cleaned = re.sub(r'[^\w\s\.\-/,:]', '', cleaned) 
    
    # Hapus spasi berlebih
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    
    # Hapus titik dua atau titik koma di awal/akhir jika ada
    cleaned = re.sub(r'^[;,\s]+|[;,\s]+$', '', cleaned) 
    cleaned = re.sub(r'^\s*:\s*|\s*:\s*$', '', cleaned) 
    
    # Perbaikan khusus untuk beberapa kasus salah deteksi
    cleaned = re.sub(r'RTIRW', 'RT/RW', cleaned, flags=re.IGNORECASE) # Koreksi typo umum
    cleaned = re.sub(r'KELIDESA', 'KEL/DESA', cleaned, flags=re.IGNORECASE) # Koreksi typo umum
    
    return cleaned.upper() # Ubah ke huruf besar untuk konsistensi

def parse_ktp_text(text):
    """
    Mem-parsing teks yang diekstrak dari KTP untuk mendapatkan detail identitas.
    """
    data = {}

    # --- Pembersihan awal teks yang sangat agresif ---
    # Ganti titik dua, titik koma, dash panjang dengan spasi/dash standar
    cleaned_text = text.replace(':', ' ').replace(';', ' ').replace('—', '-').replace('–', '-')
    
    # Khusus untuk NIK: Jika ada angka '1' atau 'I' yang menempel di 'NIK', atau spasi yang salah
    # NIK 317... -> NIK 317...
    # NIK I 317... -> NIK 317...
    # NIKI317... -> NIK 317...
    cleaned_text = re.sub(r'NIK\s*(?:[I1]\s*)?(\d{16})', r'NIK \1', cleaned_text, flags=re.IGNORECASE)
    # Menangani kasus NIK dipisah spasi tidak tepat
    cleaned_text = re.sub(r'N I K\s*(\d{16})', r'NIK \1', cleaned_text, flags=re.IGNORECASE)


    # Hapus noise seperti '3', '9', 'kg', atau angka/huruf tunggal lainnya yang tidak relevan
    # Ini mungkin terlalu agresif, sesuaikan jika menghapus data yang valid
    # cleaned_text = re.sub(r'\b(?:[A-Z0-9]{1,2}|\d{1,2})\b\s*$', '', cleaned_text, flags=re.MULTILINE) 
    
    # Menghapus 'PROVINSI DKI JAKARTA' dan 'JAKARTA BARAT' di awal dokumen atau baris
    cleaned_text = re.sub(r'(?:PROVINSI DKI JAKARTA|JAKARTA BARAT)\s*', '', cleaned_text, flags=re.IGNORECASE)
    # Hapus tanggal di bawah foto, dan teks JAKARTA BARAT yang mungkin masih ada
    # Modifikasi agar lebih fleksibel terhadap spasi dan format tanggal, asumsi di awal baris atau setelah lokasi
    cleaned_text = re.sub(r'(?:JAKARTA BARAT\s*)?\d{2}[-/]\d{2}[-/]\d{4}(?:\s*\d{2}[-/]\d{2}[-/]\d{4})?', '', cleaned_text, flags=re.IGNORECASE)


    # Split menjadi baris-baris untuk penanganan yang lebih baik
    lines = [line.strip() for line in cleaned_text.split('\n') if line.strip()]
    cleaned_text_processed_lines = "\n".join(lines) 

    # --- EKSTRAKSI FIELD BERDASARKAN POLA KATA KUNCI DAN BARIS ---
    
    extracted_fields = {}

    # NIK
    nik_match = re.search(r'NIK\s*(\d{16})', cleaned_text_processed_lines, re.IGNORECASE)
    if nik_match:
        extracted_fields['NIK'] = clean_value(nik_match.group(1))
    
    # Nama
    # Lebih fleksibel dalam mencari nama, berhenti sebelum keyword berikutnya
    nama_match = re.search(r'Nama\s*(.*?)(?=\nTempat/Tgl Lahir|\nJenis Kelamin|\nAlamat|$)', cleaned_text_processed_lines, re.IGNORECASE | re.DOTALL)
    if nama_match:
        extracted_fields['Nama'] = clean_value(nama_match.group(1))

    # Tempat/Tgl Lahir
    # Menangkap tempat lahir yang bisa multi-kata, dan tanggal lahir
    ttl_match = re.search(r'Tempat/Tgl Lahir\s*([A-Z\s\.\-]+)\s*,\s*(\d{2}[-/]\d{2}[-/]\d{4})', cleaned_text_processed_lines, re.IGNORECASE)
    if ttl_match:
        extracted_fields['Tempat Lahir'] = clean_value(ttl_match.group(1))
        extracted_fields['Tanggal Lahir'] = clean_value(ttl_match.group(2))

    # Jenis Kelamin dan Golongan Darah
    # Golongan Darah opsional
    jk_gd_match = re.search(r'Jenis Kelamin\s*(LAKI-LAKI|PEREMPUAN)\s*(?:Gol\.?\s*Darah\s*([A|B|AB|O|\-]+))?', cleaned_text_processed_lines, re.IGNORECASE)
    if jk_gd_match:
        extracted_fields['Jenis Kelamin'] = clean_value(jk_gd_match.group(1))
        if jk_gd_match.group(2): 
            extracted_fields['Golongan Darah'] = clean_value(jk_gd_match.group(2))
            
    # --- BLOK ALAMAT (Alamat, RT/RW, Kel/Desa, Kecamatan) ---
    # Membangun dictionary untuk mencari baris berdasarkan keyword
    alamat_lines_map = {}
    for i, line in enumerate(lines):
        if re.search(r'^Alamat\s*', line, re.IGNORECASE):
            alamat_lines_map['Alamat'] = line
        elif re.search(r'^RT/RW\s*', line, re.IGNORECASE):
            alamat_lines_map['RT/RW'] = line
        elif re.search(r'^(Kel/Desa|KellDesa)\s*', line, re.IGNORECASE):
            alamat_lines_map['Kel/Desa'] = line.replace('KellDesa', 'Kel/Desa') # Normalisasi teks
        elif re.search(r'^Kecamatan\s*', line, re.IGNORECASE):
            alamat_lines_map['Kecamatan'] = line

    if 'Alamat' in alamat_lines_map:
        alamat_match = re.search(r'Alamat\s*(.+)', alamat_lines_map['Alamat'], re.IGNORECASE)
        if alamat_match:
            extracted_fields['Alamat'] = clean_value(alamat_match.group(1))
            # Membersihkan sisa noise spesifik di alamat
            extracted_fields['Alamat'] = re.sub(r'\s+-\s*$', '', extracted_fields['Alamat']) # Hapus " -" di akhir
            extracted_fields['Alamat'] = re.sub(r'\s+“$', '', extracted_fields['Alamat']) # Hapus " “" di akhir

    if 'RT/RW' in alamat_lines_map:
        rtrw_match = re.search(r'RT/RW\s*(\d{3}\s*/\s*\d{3})', alamat_lines_map['RT/RW'], re.IGNORECASE)
        if rtrw_match:
            full_rtrw = clean_value(rtrw_match.group(1))
            if full_rtrw:
                parts = [p.strip() for p in full_rtrw.split('/')] # Membersihkan spasi di sekitar slash
                if len(parts) == 2:
                    extracted_fields['RT'] = clean_value(parts[0])
                    extracted_fields['RW'] = clean_value(parts[1])
                # Opsional: Jika format tidak cocok, bisa simpan seluruhnya di RT atau abaikan
                # else:
                #     extracted_fields['RT'] = full_rtrw
                #     extracted_fields['RW'] = None
            
    if 'Kel/Desa' in alamat_lines_map:
        keldesa_match = re.search(r'(Kel/Desa|KellDesa)\s*([A-Z\s\.\-]+)', alamat_lines_map['Kel/Desa'], re.IGNORECASE)
        if keldesa_match:
            extracted_fields['Kel/Desa'] = clean_value(keldesa_match.group(2)) # Group 2 karena group 1 adalah label

    if 'Kecamatan' in alamat_lines_map:
        kec_match = re.search(r'Kecamatan\s*([A-Z\s\.\-]+)', alamat_lines_map['Kecamatan'], re.IGNORECASE)
        if kec_match:
            extracted_fields['Kecamatan'] = clean_value(kec_match.group(1))
            
    # Agama
    agama_match = re.search(r'Agama\s*(ISLAM|KRISTEN|KATOLIK|HINDU|BUDHA|KONGHUCU|LAINNYA)', cleaned_text_processed_lines, re.IGNORECASE)
    if agama_match:
        extracted_fields['Agama'] = clean_value(agama_match.group(1))

    # Status Perkawinan
    status_match = re.search(r'Status Perkawinan\s*(BELUM KAWIN|KAWIN|CERAI HIDUP|CERAI MATI)', cleaned_text_processed_lines, re.IGNORECASE)
    if status_match:
        extracted_fields['Status Perkawinan'] = clean_value(status_match.group(1))

    # Pekerjaan
    # Lebih fleksibel, berhenti sebelum Kewarganegaraan atau akhir teks
    pekerjaan_match = re.search(r'Pekerjaan\s*(.*?)(?=\nKewarganegaraan|$)', cleaned_text_processed_lines, re.IGNORECASE | re.DOTALL)
    if pekerjaan_match:
        extracted_fields['Pekerjaan'] = clean_value(pekerjaan_match.group(1))

    # Kewarganegaraan
    warga_match = re.search(r'Kewarganegaraan\s*(WNI|WNA)', cleaned_text_processed_lines, re.IGNORECASE)
    if warga_match:
        extracted_fields['Kewarganegaraan'] = clean_value(warga_match.group(1))
        
    # Berlaku Hingga
    # Mencari pola 'Berlaku Hingga' diikuti oleh berbagai karakter pemisah dan kemudian tanggal
    # Atau 'SEUMUR HIDUP'. Perbaiki regex agar lebih kuat terhadap noise di antara "Hingga" dan nilai
    berlaku_match = re.search(r'Berlaku Hingga\s*[\W_]*\s*(SEUMUR HIDUP|\d{2}[-/]\d{2}[-/]\d{4})', cleaned_text_processed_lines, re.IGNORECASE)
    if berlaku_match:
        extracted_fields['Berlaku Hingga'] = clean_value(berlaku_match.group(1))
    else: # Alternatif jika "Berlaku Hingga" tidak terdeteksi jelas
        seumur_hidup_match = re.search(r'SEUMUR\s*HIDUP', cleaned_text_processed_lines, re.IGNORECASE)
        if seumur_hidup_match:
            extracted_fields['Berlaku Hingga'] = "SEUMUR HIDUP"


    return extracted_fields 

@app.route('/extract_ktp', methods=['POST'])
def extract_ktp_api(): # Ubah nama fungsi agar tidak bentrok jika ada fungsi extract_ktp lain
    if 'image' not in request.files:
        return jsonify({"error": "Tidak ada file gambar yang diunggah"}), 400

    file = request.files['image']
    if file.filename == '':
        return jsonify({"error": "File gambar kosong"}), 400

    if file:
        # Gunakan nama file sementara yang unik untuk menghindari konflik jika banyak request
        filename = f"temp_ktp_image_{uuid.uuid4().hex}.jpg"
        temp_image_path = os.path.join("./temp_images", filename) # Simpan di subdirektori temp_images

        # Pastikan direktori temp_images ada
        os.makedirs(os.path.dirname(temp_image_path), exist_ok=True)

        try:
            file.save(temp_image_path)
            extracted_text = extract_text_from_image(temp_image_path)
        finally:
            # Pastikan file sementara dihapus, bahkan jika ada error
            if os.path.exists(temp_image_path):
                os.remove(temp_image_path)

        if extracted_text:
            ktp_data = parse_ktp_text(extracted_text)
            # Filter output agar field yang tidak ditemukan tidak muncul (opsional)
            final_data = {k: v for k, v in ktp_data.items() if v is not None}
            return jsonify(final_data), 200
        else:
            return jsonify({"error": "Gagal mengekstrak teks dari gambar atau teks tidak terbaca."}), 500

if __name__ == '__main__':
    # Untuk pengujian lokal saja
    # image_file = "ktp_example-2.jpg" 
    
    # print(f"\nMengekstrak teks dari gambar: {image_file}...")
    # extracted_text = extract_text_from_image(image_file)

    # if extracted_text:
    #     print("\n--- TEKS TEREKSTRAKSI LENGKAP ---")
    #     print(extracted_text)

    #     print("\n--- HASIL PARSING DATA KTP ---")
    #     ktp_data = parse_ktp_text(extracted_text)
        
    #     field_order = [
    #         'NIK', 'Nama', 'Tempat Lahir', 'Tanggal Lahir', 'Jenis Kelamin', 'Golongan Darah',
    #         'Alamat', 'RT', 'RW', 'Kel/Desa', 'Kecamatan', 'Agama', 'Status Perkawinan',
    #         'Pekerjaan', 'Kewarganegaraan', 'Berlaku Hingga'
    #     ]

    #     for field in field_order:
    #         print(f"{field}: {ktp_data.get(field, 'TIDAK DITEMUKAN')}")
            
    # else:
    #     print("GAGAL MENGEKSTRAK TEKS.")

    # Jalankan aplikasi Flask
    app.run(debug=True, host='0.0.0.0', port=5000)