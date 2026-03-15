# ============================================================================
# ŞABLON 05 — ADIM 1 ÖZET RAPORU (Markdown)
# ============================================================================
# Bu rapor, Adım 1'in tüm çıktılarını özetler ve Adım 2'ye geçiş için
# karar noktalarını içerir. İnsan gözden geçirmesi bu rapor üzerinden yapılır.
# Üretici: generate_summary_report.py (otomatik derleme)
# ============================================================================

# Kaynak Veritabanı Keşif Raporu

**Veritabanı:** ecommerce_prod
**Platform:** PostgreSQL 15.4
**Taranan şema:** public
**Rapor tarihi:** 2026-03-13
**Durum:** 🟡 İnsan onayı bekliyor

---

## 1. Genel Bakış

| Metrik | Değer |
|--------|-------|
| Taranan tablo sayısı | 8 |
| Taranan kolon sayısı | 62 |
| Toplam satır (tahmini) | ~42.5M |
| Toplam disk boyutu | ~24.5 GB |
| Tespit edilen FK ilişkisi | 9 |
| Tespit edilen implicit ilişki | 2 |
| PII kolonu | 4 |
| Veri kalitesi sorunu | 6 |

---

## 2. Tablo Haritası

| Tablo | Satır | BK Adayı | Önerilen DV Tipi | Kritiklik |
|-------|-------|----------|-------------------|-----------|
| customers | 1.25M | customer_uuid | Hub | 🔴 Yüksek |
| orders | 8.5M | order_number | Hub | 🔴 Yüksek |
| order_items | 22M | — | Link (Order↔Product) | 🔴 Yüksek |
| products | 185K | sku | Hub | 🔴 Yüksek |
| categories | 2.4K | category_id | Hub (referans) | 🟡 Orta |
| customer_addresses | 2.8M | address_id | Satellite / Hub | 🟡 Orta |
| inventory | 420K | — | Link (Product↔Warehouse) | 🟡 Orta |
| refunds | 1.1M | refund_number | Hub | 🔴 Yüksek |

---

## 3. Önerilen Data Vault Modeli Özet

### Hub'lar (6)
| Hub | Business Key | Kaynak | Güven |
|-----|-------------|--------|-------|
| hub_customer | customer_uuid | customers | ✅ %99 |
| hub_order | order_number | orders | ✅ %99 |
| hub_product | sku | products | ✅ %99 |
| hub_refund | refund_number | refunds | ✅ %95 |
| hub_warehouse | warehouse_code | inventory | 🟡 %85 |
| hub_category | category_id | categories | 🟡 %80 |

### Link'ler (5)
| Link | Hub'lar | Kaynak |
|------|---------|--------|
| link_order_customer | hub_order ↔ hub_customer | orders |
| link_order_product | hub_order ↔ hub_product | order_items |
| link_product_category | hub_product ↔ hub_category | products |
| link_product_warehouse | hub_product ↔ hub_warehouse | inventory |
| link_refund_order | hub_refund ↔ hub_order | refunds |

### Satellite'ler (8)
| Satellite | Parent | SCD | Kolon Sayısı |
|-----------|--------|-----|-------------|
| sat_customer_details | hub_customer | Type 2 | 5 |
| sat_customer_pii | hub_customer | Type 2 | 3 (şifreli) |
| sat_order_status | hub_order | Type 2 | 1 |
| sat_order_details | hub_order | Type 1 | 5 |
| sat_product_details | hub_product | Type 2 | 4 |
| sat_order_product_detail | link_order_product | Type 1 | 3 |
| sat_inventory_levels | link_product_warehouse | Type 2 | 3 |
| sat_refund_details | hub_refund | Type 2 | 3 |

---

## 4. Veri Kalitesi Özeti

### Kritik Sorunlar (hemen çözülmeli)
- ⛔ `inventory.quantity_available` — 12 satırda negatif stok değeri

### Uyarılar (ETL'de ele alınmalı)
- ⚠️ `customers.phone` — %28 format tutarsızlığı → normalizasyon gerekli
- ⚠️ `orders.order_total` ↔ `order_items.line_total` tutarlılık kontrolü

### Bilgi (izlenmeli)
- ℹ️ `customers.customer_segment` — %8.2 NULL (2022-06 öncesi) → default 'unknown'
- ℹ️ `customers.email` — 50 test hesabı → filtrele
- ℹ️ `customer_addresses.postal_code` — %22 NULL → opsiyonel alan

---

## 5. PII ve KVKK Uyumluluk

| Tablo | Kolon | PII Tipi | KVKK Kategorisi | Maskeleme |
|-------|-------|----------|-----------------|-----------|
| customers | email | E-posta | Kimlik Bilgisi | a***@g***.com |
| customers | full_name | Kişi adı | Kimlik Bilgisi | M*** Y*** |
| customers | phone | Telefon | İletişim Bilgisi | +90 5** *** ** 42 |
| customer_addresses | full_address | Adres | İletişim Bilgisi | ***** Mah. ... |

**Öneri:** PII alanları ayrı satellite (`sat_customer_pii`) olarak AES-256
şifreleme ile tutulmalıdır. KVKK silme talebi geldiğinde sadece bu satellite
silinir; hub ve diğer satellite'ler korunur.

---

## 6. CDC Strateji Önerisi

| Tablo | CDC Kolonu | Yöntem | Index Var mı |
|-------|-----------|--------|-------------|
| customers | updated_at | Timestamp delta | ✅ |
| orders | updated_at | Timestamp delta | ✅ |
| order_items | — | Full load veya parent FK | ❌ |
| products | updated_at | Timestamp delta | ✅ |
| categories | — | Full load (küçük tablo) | — |
| customer_addresses | — | Full load veya customer FK | ❌ |
| inventory | updated_at | Timestamp delta | ✅ |
| refunds | created_at | Timestamp delta | ✅ |

---

## 7. İnsan Onayı Gereken Kararlar

Aşağıdaki noktalar otomatik olarak belirlenememiştir ve insan değerlendirmesi
gerektirir:

### ❓ Karar 1: customer_addresses — Hub mu Satellite mi?
- **Seçenek A:** `hub_address` olarak ayrı hub → orders ile link kurulur
- **Seçenek B:** `sat_customer_address` olarak customer hub'ının satellite'i
- **AI önerisi:** Sipariş adresi (shipping_address_id) ilişkisi olduğundan
  ayrı hub tercih edilir (Seçenek A), ancak adres bağımsız izlenmeyecekse
  satellite yeterlidir.
- **Karar:** ____________________

### ❓ Karar 2: hub_warehouse — Ayrı tablo gerekli mi?
- Şu anda sadece 3 depo var ve referans tablosu yok.
- **Seçenek A:** hub_warehouse oluştur, warehouse_code business key olsun
- **Seçenek B:** warehouse_code'u satellite alanı olarak tut
- **AI önerisi:** Gelecekte depo sayısı artabilir → hub tercih edilir (Seçenek A)
- **Karar:** ____________________

### ❓ Karar 3: refunds — Hub mu Link mi?
- **Seçenek A:** `hub_refund` → bağımsız iş varlığı olarak izle
- **Seçenek B:** `link_order_refund` → orders'ın bir ilişkisi olarak tut
- **AI önerisi:** İade numarası bağımsız bir tanımlayıcı olduğundan hub tercih
  edilir, ardından link_refund_order ile sipariş ilişkisi kurulur.
- **Karar:** ____________________

### ❓ Karar 4: Mükerrer müşteri kayıtları nasıl ele alınsın?
- 342 potansiyel mükerrer müşteri grubu tespit edildi (aynı isim+telefon).
- **Seçenek A:** DW'da Same-As Link ile eşle
- **Seçenek B:** Kaynak CRM'de temizle, DW'ya temiz veri yükle
- **Seçenek C:** Her iki kaydı da yükle, raporlama katmanında birleştir
- **AI önerisi:** Seçenek A (Same-As Link) — kaynak veri bozulmaz, DW'da
  eşleme yapılır ve gerektiğinde geri alınabilir.
- **Karar:** ____________________

---

## 8. Sonraki Adım (Adım 2'ye Geçiş)

Yukarıdaki kararlar onaylandıktan sonra:

1. ✅ Semantik katalog onaylanır → `catalog_version: 1.0.0-approved`
2. ✅ Adım 2 başlatılır → Entity ve ilişki tespiti (AI tabanlı)
3. ✅ DDL üretimi için hedef platform seçilir (Snowflake / Databricks / BigQuery)
4. ✅ dbt proje yapısı oluşturulur

---

**Rapor sonu.**
Oluşturan: DW Automation Pipeline v1.0
İncelenmesi gereken dosyalar:
- `01_metadata_raw.yaml` — Ham metadata
- `02_data_profile.yaml` — Profiling sonuçları
- `03_semantic_catalog.yaml` — Semantik katalog
- `04_llm_prompt_templates.yaml` — Kullanılan LLM prompt'ları
