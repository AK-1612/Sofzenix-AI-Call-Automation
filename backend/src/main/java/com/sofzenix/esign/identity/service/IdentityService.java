package com.sofzenix.esign.identity.service;

import com.sofzenix.esign.common.exception.ApiException;
import com.sofzenix.esign.identity.dto.AuthDtos.*;
import com.sofzenix.esign.identity.model.Organization;
import com.sofzenix.esign.identity.model.Role;
import com.sofzenix.esign.identity.model.UserAccount;
import com.sofzenix.esign.identity.repository.OrganizationRepository;
import com.sofzenix.esign.identity.repository.UserAccountRepository;
import com.sofzenix.esign.identity.security.AuthenticatedUser;
import com.sofzenix.esign.identity.security.JwtTokenProvider;
import org.springframework.http.HttpStatus;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

@Service
public class IdentityService {

    private final OrganizationRepository organizationRepository;
    private final UserAccountRepository userRepository;
    private final PasswordEncoder passwordEncoder;
    private final JwtTokenProvider tokenProvider;

    public IdentityService(
            OrganizationRepository organizationRepository,
            UserAccountRepository userRepository,
            PasswordEncoder passwordEncoder,
            JwtTokenProvider tokenProvider) {
        this.organizationRepository = organizationRepository;
        this.userRepository = userRepository;
        this.passwordEncoder = passwordEncoder;
        this.tokenProvider = tokenProvider;
    }

    @Transactional
    public AuthResponse register(RegisterRequest req) {
        if (userRepository.existsByEmailIgnoreCase(req.email())) {
            throw new ApiException(HttpStatus.CONFLICT, "Email is already registered");
        }

        String baseSlug = req.organizationName().toLowerCase()
                .replaceAll("[^a-z0-9]+", "-")
                .replaceAll("^-|-$", "");
        if (baseSlug.isBlank()) baseSlug = "org";
        String slug = baseSlug;
        int suffix = 1;
        while (organizationRepository.existsBySlug(slug)) {
            slug = baseSlug + "-" + suffix++;
        }

        Organization org = new Organization();
        org.setName(req.organizationName().trim());
        org.setSlug(slug);
        org.setPlanTier("PRO");
        org = organizationRepository.save(org);

        UserAccount user = new UserAccount();
        user.setOrganizationId(org.getId());
        user.setEmail(req.email().trim().toLowerCase());
        user.setFullName(req.fullName().trim());
        user.setPasswordHash(passwordEncoder.encode(req.password()));
        user.setRole(Role.ADMIN);
        user.setLastLoginAt(OffsetDateTime.now());
        user = userRepository.save(user);

        return buildAuthResponse(user, org);
    }

    @Transactional
    public AuthResponse login(LoginRequest req) {
        UserAccount user = userRepository.findByEmailIgnoreCase(req.email().trim())
                .orElseThrow(() -> new ApiException(HttpStatus.UNAUTHORIZED, "Invalid email or password"));

        if (!user.isActive() || !passwordEncoder.matches(req.password(), user.getPasswordHash())) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "Invalid email or password");
        }

        user.setLastLoginAt(OffsetDateTime.now());
        userRepository.save(user);

        Organization org = organizationRepository.findById(user.getOrganizationId())
                .orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "Organization not found"));

        return buildAuthResponse(user, org);
    }

    public UserResponse getMe(AuthenticatedUser current) {
        UserAccount user = userRepository.findById(current.userId())
                .orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "User not found"));
        return toUserResponse(user);
    }

    public OrganizationResponse getOrganization(UUID orgId) {
        Organization org = organizationRepository.findById(orgId)
                .orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "Organization not found"));
        return new OrganizationResponse(
                org.getId(), org.getName(), org.getSlug(), org.getPlanTier(),
                org.getGstNumber(), org.isActive(), org.getCreatedAt()
        );
    }

    public List<UserResponse> listOrgUsers(UUID orgId) {
        return userRepository.findAllByOrganizationIdOrderByCreatedAtAsc(orgId)
                .stream()
                .map(this::toUserResponse)
                .toList();
    }

    @Transactional
    public UserResponse inviteUser(UUID orgId, InviteUserRequest req) {
        if (userRepository.existsByEmailIgnoreCase(req.email())) {
            throw new ApiException(HttpStatus.CONFLICT, "Email is already registered");
        }
        UserAccount user = new UserAccount();
        user.setOrganizationId(orgId);
        user.setEmail(req.email().trim().toLowerCase());
        user.setFullName(req.fullName().trim());
        user.setRole(req.role() != null ? req.role() : Role.MEMBER);
        String rawPassword = (req.password() != null && !req.password().isBlank()) ? req.password() : "Welcome@123";
        user.setPasswordHash(passwordEncoder.encode(rawPassword));
        user = userRepository.save(user);
        return toUserResponse(user);
    }

    @Transactional
    public UserResponse updateUser(UUID orgId, UUID userId, UpdateRoleRequest req) {
        UserAccount user = userRepository.findById(userId)
                .filter(u -> u.getOrganizationId().equals(orgId))
                .orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "User not found"));
        if (req.role() != null) user.setRole(req.role());
        if (req.active() != null) user.setActive(req.active());
        return toUserResponse(userRepository.save(user));
    }

    private AuthResponse buildAuthResponse(UserAccount user, Organization org) {
        AuthenticatedUser principal = new AuthenticatedUser(
                user.getId(), org.getId(), user.getEmail(), user.getRole(), user.getFullName()
        );
        String token = tokenProvider.generateToken(principal);
        return new AuthResponse(
                token, user.getId(), org.getId(), org.getName(),
                user.getEmail(), user.getFullName(), user.getRole()
        );
    }

    private UserResponse toUserResponse(UserAccount user) {
        return new UserResponse(
                user.getId(), user.getOrganizationId(), user.getEmail(),
                user.getFullName(), user.getRole(), user.isActive(),
                user.getLastLoginAt(), user.getCreatedAt()
        );
    }
}
