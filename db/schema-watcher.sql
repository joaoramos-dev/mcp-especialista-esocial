-- eSocial Knowledge - Schema para Auto-Manutenção (Tópico 6)
-- Controle de versões, hashes e sincronização

-- Tabela system_metadata para controle de sincronização
-- Usa a tabela metadata existente com chaves específicas para watcher
-- Chaves usadas:
--   xsd_hash        - SHA-256 do ZIP dos XSDs
--   mos_hash        - SHA-256 do PDF do MOS
--   nt_hashes       - JSON com hash de cada NT
--   last_sync       - Timestamp da última sincronização
--   sync_status     - running | success | failed
--   sync_log        - Array com histórico de sincronizações

-- Inserir valores iniciais se não existirem
INSERT INTO metadata (chave, valor, updated_at)
VALUES 
    ('xsd_hash', '""', NOW()),
    ('mos_hash', '""', NOW()),
    ('nt_hashes', '{}', NOW()),
    ('last_sync', 'null', NOW()),
    ('sync_status', '"idle"', NOW()),
    ('sync_log', '[]', NOW()),
    ('watcher_config', '{"interval_hours": 24, "enabled": true}', NOW())
ON CONFLICT (chave) DO NOTHING;

-- Índice para consultas frequentes do watcher
CREATE INDEX IF NOT EXISTS idx_metadata_chave ON metadata(chave);
