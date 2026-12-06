package com.sofzenix.esign.identity.controller;

import com.sofzenix.esign.identity.dto.AuthDtos.*;
import com.sofzenix.esign.identity.security.AuthenticatedUser;
import com.sofzenix.esign.identity.service.IdentityService;
import jakarta.validation.Valid;
import org.springframework.http.ResponseEntity;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/identity")
public class IdentityController {

    private final IdentityService identityService;

    public IdentityController(IdentityService identityService) {
        this.identityService = identityService;
    }

    @GetMapping("/organization")
    public ResponseEntity<OrganizationResponse> getOrganization(@AuthenticationPrincipal AuthenticatedUser user) {
        return ResponseEntity.ok(identityService.getOrganization(user.organizationId()));
    }

    @GetMapping("/users")
    public ResponseEntity<List<UserResponse>> listUsers(@AuthenticationPrincipal AuthenticatedUser user) {
        return ResponseEntity.ok(identityService.listOrgUsers(user.organizationId()));
    }

    @PostMapping("/users/invite")
    @PreAuthorize("hasAnyRole('ADMIN','MANAGER')")
    public ResponseEntity<UserResponse> inviteUser(
            @AuthenticationPrincipal AuthenticatedUser user,
            @Valid @RequestBody InviteUserRequest request) {
        return ResponseEntity.ok(identityService.inviteUser(user.organizationId(), request));
    }

    @PatchMapping("/users/{userId}")
    @PreAuthorize("hasRole('ADMIN')")
    public ResponseEntity<UserResponse> updateUser(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable UUID userId,
            @RequestBody UpdateRoleRequest request) {
        return ResponseEntity.ok(identityService.updateUser(user.organizationId(), userId, request));
    }
}
