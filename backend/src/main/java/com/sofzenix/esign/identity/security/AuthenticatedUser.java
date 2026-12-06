package com.sofzenix.esign.identity.security;

import com.sofzenix.esign.identity.model.Role;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;

import java.util.UUID;

public record AuthenticatedUser(
        UUID userId,
        UUID organizationId,
        String email,
        Role role,
        String fullName
) {
    public static AuthenticatedUser current() {
        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth != null && auth.getPrincipal() instanceof AuthenticatedUser user) {
            return user;
        }
        return null;
    }
}
