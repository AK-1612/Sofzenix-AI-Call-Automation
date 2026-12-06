package com.sofzenix.esign.analytics.service;

import com.sofzenix.esign.analytics.model.AuditLog;
import com.sofzenix.esign.analytics.repository.AuditLogRepository;
import com.sofzenix.esign.common.storage.StorageService;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

@Service
public class AuditService {

    private final AuditLogRepository auditLogRepository;

    public AuditService(AuditLogRepository auditLogRepository) {
        this.auditLogRepository = auditLogRepository;
    }

    @Transactional
    public AuditLog record(UUID orgId, UUID actorUserId, String actorEmail,
                           String action, String entityType, String entityId, String details) {
        String prevHash = auditLogRepository.findTop1ByOrganizationIdOrderByCreatedAtDesc(orgId)
                .map(AuditLog::getEventHash)
                .orElse("GENESIS");

        OffsetDateTime now = OffsetDateTime.now();
        String payload = orgId + "|" + actorUserId + "|" + action + "|" + entityType + "|" + entityId + "|" + details + "|" + prevHash + "|" + now;
        String eventHash = StorageService.sha256Hex(payload.getBytes(StandardCharsets.UTF_8));

        AuditLog log = new AuditLog();
        log.setOrganizationId(orgId);
        log.setActorUserId(actorUserId);
        log.setActorEmail(actorEmail);
        log.setAction(action);
        log.setEntityType(entityType);
        log.setEntityId(entityId);
        log.setDetails(details);
        log.setPreviousHash(prevHash);
        log.setEventHash(eventHash);
        log.setCreatedAt(now);
        return auditLogRepository.save(log);
    }

    public List<AuditLog> listRecent(UUID orgId) {
        return auditLogRepository.findTop100ByOrganizationIdOrderByCreatedAtDesc(orgId);
    }
}
