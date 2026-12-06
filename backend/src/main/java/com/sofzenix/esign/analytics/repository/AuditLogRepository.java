package com.sofzenix.esign.analytics.repository;

import com.sofzenix.esign.analytics.model.AuditLog;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

public interface AuditLogRepository extends JpaRepository<AuditLog, UUID> {
    List<AuditLog> findTop100ByOrganizationIdOrderByCreatedAtDesc(UUID organizationId);
    Optional<AuditLog> findTop1ByOrganizationIdOrderByCreatedAtDesc(UUID organizationId);
}
