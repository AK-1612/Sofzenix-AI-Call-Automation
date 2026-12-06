package com.sofzenix.esign.identity.dto;

import com.sofzenix.esign.identity.model.Role;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;

import java.time.OffsetDateTime;
import java.util.UUID;

public class AuthDtos {

    public record LoginRequest(
            @NotBlank @Email String email,
            @NotBlank String password
    ) {}

    public record RegisterRequest(
            @NotBlank String organizationName,
            @NotBlank String fullName,
            @NotBlank @Email String email,
            @NotBlank String password
    ) {}

    public record AuthResponse(
            String token,
            UUID userId,
            UUID organizationId,
            String organizationName,
            String email,
            String fullName,
            Role role
    ) {}

    public record UserResponse(
            UUID id,
            UUID organizationId,
            String email,
            String fullName,
            Role role,
            boolean active,
            OffsetDateTime lastLoginAt,
            OffsetDateTime createdAt
    ) {}

    public record InviteUserRequest(
            @NotBlank String fullName,
            @NotBlank @Email String email,
            Role role,
            String password
    ) {}

    public record UpdateRoleRequest(
            Role role,
            Boolean active
    ) {}

    public record OrganizationResponse(
            UUID id,
            String name,
            String slug,
            String planTier,
            String gstNumber,
            boolean active,
            OffsetDateTime createdAt
    ) {}
}
