package com.sofzenix.esign.common.storage;

import com.sofzenix.esign.common.exception.ApiException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.UUID;

@Service
public class StorageService {

    private final Path rootDir;

    public StorageService(@Value("${sofzenix.storage.local-dir:./data/storage}") String localDir) {
        this.rootDir = Paths.get(localDir).toAbsolutePath().normalize();
        try {
            Files.createDirectories(this.rootDir);
        } catch (IOException e) {
            throw new IllegalStateException("Could not initialize storage directory: " + this.rootDir, e);
        }
    }

    public StoredObject store(UUID organizationId, UUID documentId, int version, String fileName, byte[] bytes) {
        try {
            String safeName = fileName.replaceAll("[^a-zA-Z0-9._-]", "_");
            Path relative = Paths.get(organizationId.toString(), documentId.toString(), "v" + version + "_" + safeName);
            Path target = rootDir.resolve(relative).normalize();
            if (!target.startsWith(rootDir)) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "Invalid storage path");
            }
            Files.createDirectories(target.getParent());
            Files.write(target, bytes);
            String sha256 = sha256Hex(bytes);
            return new StoredObject(relative.toString(), sha256, bytes.length);
        } catch (IOException e) {
            throw new ApiException(HttpStatus.INTERNAL_SERVER_ERROR, "Failed to store document file: " + e.getMessage());
        }
    }

    public byte[] load(String storagePath) {
        try {
            Path target = rootDir.resolve(storagePath).normalize();
            if (!target.startsWith(rootDir) || !Files.exists(target)) {
                throw new ApiException(HttpStatus.NOT_FOUND, "Stored document file not found");
            }
            return Files.readAllBytes(target);
        } catch (IOException e) {
            throw new ApiException(HttpStatus.INTERNAL_SERVER_ERROR, "Failed to read stored file: " + e.getMessage());
        }
    }

    public static String sha256Hex(byte[] bytes) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(md.digest(bytes));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    public record StoredObject(String storagePath, String checksumSha256, long sizeBytes) {}
}
