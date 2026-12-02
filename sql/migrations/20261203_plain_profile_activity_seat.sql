-- 资料/期望改明文；席位回到 activity；删除 activity_seat。
-- 旧密文资料无法自动还原明文；legacy_seal 会补列、建索引并删废表。

ALTER TABLE `activity`
    ADD COLUMN `girl_passport_id` BIGINT UNSIGNED NOT NULL DEFAULT 0 AFTER `start_time`;
ALTER TABLE `activity`
    ADD COLUMN `boy_passport_id` BIGINT UNSIGNED NOT NULL DEFAULT 0 AFTER `girl_passport_id`;

ALTER TABLE `activity`
    ADD KEY `idx_boy_state_start` (`boy_passport_id`, `state`, `start_time`);
ALTER TABLE `activity`
    ADD KEY `idx_girl_state_start` (`girl_passport_id`, `state`, `start_time`);

ALTER TABLE `profile_attr`
    ADD COLUMN `value_text` VARCHAR(512) NOT NULL DEFAULT '' AFTER `dim_key`;
ALTER TABLE `profile_attr`
    ADD COLUMN `value_min` INT NOT NULL DEFAULT 0 AFTER `value_text`;
ALTER TABLE `profile_attr`
    ADD COLUMN `value_max` INT NOT NULL DEFAULT 0 AFTER `value_min`;

DROP TABLE IF EXISTS `activity_seat`;
