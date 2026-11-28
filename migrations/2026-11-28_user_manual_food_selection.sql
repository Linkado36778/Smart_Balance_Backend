-- ---------------------------------------------------------------------------
-- Migration 2026-11-28: selecao manual obrigatoria de alimento por usuario
--
-- Contexto: cada usuario pode exigir que todo reconhecimento de alimento seja
-- confirmado manualmente na balanca, independentemente da confianca calculada
-- pelo SigLIP (GET/PATCH /user/{user_id}/settings).
--
-- Coluna adicionada:
--   "User".require_manual_food_selection BOOLEAN NOT NULL DEFAULT FALSE
--     FALSE (padrao) = comportamento anterior: selecao manual somente quando a
--                      confianca for < RECOGNITION_MIN_AUTO_CONFIDENCE ou o
--                      resultado for ambiguo.
--     TRUE           = todo alimento reconhecido exige confirmacao manual.
--   Usuarios existentes recebem FALSE. Imagens rejeitadas (sem alimento) nunca
--   geram candidatos, qualquer que seja o valor.
--
-- SGBD: PostgreSQL (shared/database.py monta a URL postgresql://).
-- A API aplica este UP automaticamente no startup (shared/database.py:
-- ensure_user_settings_schema), de forma idempotente. Este arquivo documenta a
-- mudanca e permite aplicar/reverter manualmente. Pode ser executado varias
-- vezes: IF NOT EXISTS nao altera a coluna nem os valores ja salvos.
-- ---------------------------------------------------------------------------

-- ============================== UP =========================================
BEGIN;

ALTER TABLE "User"
    ADD COLUMN IF NOT EXISTS require_manual_food_selection BOOLEAN NOT NULL DEFAULT FALSE;

COMMIT;

-- ============================== DOWN =======================================
-- ATENCAO: o DOWN apaga as preferencias salvas pelos usuarios. Faca backup
-- (scripts/backup-db.sh) antes. Nao e executado automaticamente; o codigo
-- desta versao espera a coluna (o startup a recria vazia, com FALSE).
--
-- BEGIN;
-- ALTER TABLE "User" DROP COLUMN IF EXISTS require_manual_food_selection;
-- COMMIT;
